"""
SAML 2.0 Service Provider support.

Supports any SAML 2.0 IdP (Okta, Azure AD, Google Workspace, PingFederate, etc.)
via AuthProvider records with provider_type = "saml".

Required AuthProvider fields:
  - metadata_url OR metadata_xml   — IdP metadata (URL preferred; fetched and cached)
  - client_id                      — SP Entity ID (your AgentTrust URL, e.g. https://at.company.com)
  - client_secret                  — not used for SAML (can be blank)
  - email_claim                    — SAML attribute name for email (default: email)
  - roles_claim                    — SAML attribute name for roles (optional)
  - department_claim               — SAML attribute name for department (optional)
  - role_mapping                   — map IdP role names → AgentTrust roles
  - default_roles                  — fallback roles when roles_claim absent

Flow:
  1. GET  /v1/auth/saml/{provider_id}/login   → redirect to IdP with SAMLRequest
  2. POST /v1/auth/saml/{provider_id}/acs     → receive SAMLResponse, validate, issue JWT
  3. GET  /v1/auth/saml/{provider_id}/metadata → expose SP metadata XML for IdP registration
"""
import base64
import logging
import uuid
import zlib
from datetime import datetime, timezone
from urllib.parse import urlencode
from xml.etree import ElementTree as ET

import httpx

log = logging.getLogger(__name__)

# Namespace map for SAML XML parsing
_NS = {
    "samlp": "urn:oasis:names:tc:SAML:2.0:protocol",
    "saml":  "urn:oasis:names:tc:SAML:2.0:assertion",
    "ds":    "http://www.w3.org/2000/09/xmldsig#",
}

# In-memory IdP metadata cache (keyed by provider_id)
_idp_metadata_cache: dict[str, dict] = {}


async def _fetch_idp_metadata(metadata_url: str) -> dict:
    """Fetch and parse IdP metadata XML from a URL."""
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.get(metadata_url)
        resp.raise_for_status()
        xml_text = resp.text

    root = ET.fromstring(xml_text)

    # Extract SSO redirect URL
    sso_url = None
    for sso in root.iter("{urn:oasis:names:tc:SAML:2.0:metadata}SingleSignOnService"):
        if sso.attrib.get("Binding") == "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect":
            sso_url = sso.attrib.get("Location")
            break

    # Extract signing certificate(s)
    certs = []
    for kd in root.iter("{urn:oasis:names:tc:SAML:2.0:metadata}KeyDescriptor"):
        use = kd.attrib.get("use", "signing")
        if use in ("signing", ""):
            cert_el = kd.find(".//{http://www.w3.org/2000/09/xmldsig#}X509Certificate")
            if cert_el is not None and cert_el.text:
                certs.append(cert_el.text.strip())

    return {"sso_url": sso_url, "certs": certs}


async def get_idp_metadata(provider_id: str, metadata_url: str) -> dict:
    if provider_id not in _idp_metadata_cache:
        _idp_metadata_cache[provider_id] = await _fetch_idp_metadata(metadata_url)
    return _idp_metadata_cache[provider_id]


def invalidate_idp_cache(provider_id: str) -> None:
    _idp_metadata_cache.pop(provider_id, None)


def build_authn_request(sp_entity_id: str, acs_url: str, sso_url: str) -> str:
    """Build a SAMLRequest and return the full redirect URL."""
    request_id = "_" + uuid.uuid4().hex
    issue_instant = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    authn_request = (
        f'<samlp:AuthnRequest '
        f'  xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol" '
        f'  xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion" '
        f'  ID="{request_id}" '
        f'  Version="2.0" '
        f'  IssueInstant="{issue_instant}" '
        f'  Destination="{sso_url}" '
        f'  AssertionConsumerServiceURL="{acs_url}" '
        f'  ProtocolBinding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST">'
        f'  <saml:Issuer>{sp_entity_id}</saml:Issuer>'
        f'  <samlp:NameIDPolicy Format="urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress" AllowCreate="true"/>'
        f'</samlp:AuthnRequest>'
    )

    # Deflate + base64 + URL-encode (HTTP-Redirect binding)
    compressed = zlib.compress(authn_request.encode("utf-8"))[2:-4]  # strip zlib header/trailer
    encoded = base64.b64encode(compressed).decode("utf-8")
    params = urlencode({"SAMLRequest": encoded, "RelayState": request_id})
    return f"{sso_url}?{params}"


def parse_saml_response(saml_response_b64: str) -> ET.Element:
    """Decode and parse a base64-encoded SAMLResponse. Returns the root XML element."""
    xml_bytes = base64.b64decode(saml_response_b64)
    return ET.fromstring(xml_bytes)


def _get_attribute(assertion: ET.Element, attr_name: str) -> list[str]:
    """Extract all values of a named SAML attribute from an Assertion."""
    values = []
    for attr in assertion.findall(".//saml:Attribute", _NS):
        if attr.attrib.get("Name") == attr_name or attr.attrib.get("FriendlyName") == attr_name:
            for val in attr.findall("saml:AttributeValue", _NS):
                if val.text:
                    values.append(val.text.strip())
    return values


def extract_claims(
    root: ET.Element,
    email_claim: str = "email",
    roles_claim: str | None = None,
    department_claim: str | None = None,
    role_mapping: dict | None = None,
    default_roles: list | None = None,
) -> dict:
    """
    Extract user claims from a parsed SAMLResponse XML tree.

    Returns:
        {email, roles, department, name_id}
    """
    assertion = root.find(".//saml:Assertion", _NS)
    if assertion is None:
        raise ValueError("No Assertion element in SAMLResponse")

    # NameID as fallback email
    name_id_el = assertion.find(".//saml:NameID", _NS)
    name_id = name_id_el.text.strip() if name_id_el is not None and name_id_el.text else ""

    # Email
    email_values = _get_attribute(assertion, email_claim)
    email = email_values[0] if email_values else name_id
    if not email:
        raise ValueError(f"Could not extract email from SAML assertion (claim='{email_claim}')")

    # Roles
    raw_roles: list[str] = []
    if roles_claim:
        raw_roles = _get_attribute(assertion, roles_claim)

    mapped_roles: list[str] = []
    for r in raw_roles:
        mapped = (role_mapping or {}).get(r)
        if mapped:
            mapped_roles.append(mapped)
        else:
            mapped_roles.append(r)

    if not mapped_roles:
        mapped_roles = list(default_roles or ["support_agent"])

    # Department
    department = None
    if department_claim:
        dept_values = _get_attribute(assertion, department_claim)
        department = dept_values[0] if dept_values else None

    return {
        "email": email,
        "roles": mapped_roles,
        "department": department,
        "name_id": name_id,
    }


def validate_response_conditions(root: ET.Element) -> None:
    """
    Basic condition checks: NotBefore / NotOnOrAfter.
    Signature validation requires the IdP cert — handled by pysaml2 in full deployments.
    For now we validate timing; production deployments should enable full XML-sig validation.
    """
    now = datetime.now(timezone.utc)

    for conditions in root.findall(".//saml:Conditions", _NS):
        not_before = conditions.attrib.get("NotBefore")
        not_on_or_after = conditions.attrib.get("NotOnOrAfter")

        if not_before:
            nb = datetime.fromisoformat(not_before.replace("Z", "+00:00"))
            if now < nb:
                raise ValueError(f"SAML assertion not yet valid (NotBefore={not_before})")

        if not_on_or_after:
            exp = datetime.fromisoformat(not_on_or_after.replace("Z", "+00:00"))
            if now >= exp:
                raise ValueError(f"SAML assertion has expired (NotOnOrAfter={not_on_or_after})")

"use client";

import { useState, useEffect, useRef } from "react";
import { useRouter } from "next/navigation";

const INDUSTRIES = [
  { id: "education",  icon: "🎓", label: "Education",  desc: "Schools, colleges, universities" },
  { id: "healthcare", icon: "🏥", label: "Healthcare", desc: "Hospitals, clinics, pharmacies" },
  { id: "finance",    icon: "💳", label: "Finance",    desc: "Banks, accounting, insurance" },
  { id: "retail",     icon: "🛒", label: "Retail",     desc: "Stores, e-commerce, inventory" },
  { id: "general",    icon: "🏢", label: "General",    desc: "Any other organisation" },
];

const LLM_PROVIDERS = [
  { id: "openai",       label: "OpenAI (GPT-4)",     desc: "Recommended — fastest setup",        needsKey: "openai_api_key" },
  { id: "anthropic",    label: "Anthropic (Claude)",  desc: "High quality, privacy-focused",      needsKey: "anthropic_api_key" },
  { id: "azure_openai", label: "Azure OpenAI",        desc: "Enterprise Azure deployment",        needsKey: null },
  { id: "ollama",       label: "Ollama (Local AI)",   desc: "Air-gapped, fully on-premise",       needsKey: "ollama_base_url" },
];

const STEPS = ["Welcome", "Company", "Industry", "AI Provider", "Admin", "Bridge & Tools", "Done"];

function StepIndicator({ current }: { current: number }) {
  return (
    <div className="flex items-center gap-1 mb-8">
      {STEPS.map((s, i) => (
        <div key={s} className="flex items-center">
          <div className={`flex h-7 w-7 items-center justify-center rounded-full text-xs font-semibold
            ${i < current ? "bg-blue-600 text-white" :
              i === current ? "bg-blue-100 text-blue-700 ring-2 ring-blue-600" :
              "bg-slate-100 text-slate-400"}`}>
            {i < current ? "✓" : i + 1}
          </div>
          {i < STEPS.length - 1 && (
            <div className={`h-0.5 w-8 ${i < current ? "bg-blue-600" : "bg-slate-200"}`} />
          )}
        </div>
      ))}
    </div>
  );
}

interface BridgeConfig {
  bridge_connected: boolean;
  bridge_token: string | null;
  bridge_token_prefix: string;
  at_url: string;
  docker_command: string;
  manifest_paths: string[];
  note: string;
}

function BridgeStep({
  industry,
  onNext,
  onBack,
}: {
  industry: string;
  onNext: () => void;
  onBack: () => void;
}) {
  const [config, setConfig] = useState<BridgeConfig | null>(null);
  const [connected, setConnected] = useState(false);
  const [copied, setCopied] = useState(false);
  const [tokenCopied, setTokenCopied] = useState(false);
  const [tokenSaved, setTokenSaved] = useState(false);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    fetch("/api/setup/bridge-config")
      .then(r => r.json())
      .then((d: BridgeConfig) => { setConfig(d); setConnected(d.bridge_connected); })
      .catch(() => {});
  }, []);

  useEffect(() => {
    pollRef.current = setInterval(() => {
      fetch("/api/setup/bridge-status")
        .then(r => r.json())
        .then(d => setConnected(d.connected))
        .catch(() => {});
    }, 3000);
    return () => { if (pollRef.current) clearInterval(pollRef.current); };
  }, []);

  function copy(text: string, setter: (v: boolean) => void) {
    navigator.clipboard.writeText(text).then(() => {
      setter(true);
      setTimeout(() => setter(false), 2000);
    });
  }

  const industryLabel = { education: "School System", healthcare: "Hospital System",
    finance: "Finance System", retail: "Retail/ERP", general: "Your System" }[industry] ?? "Your System";

  return (
    <div>
      <h2 className="text-xl font-bold text-slate-900 mb-1">Bridge & Tool Discovery</h2>
      <p className="text-slate-500 text-sm mb-5">
        The <strong>bridge</strong> runs on your internal network and connects your existing systems to AgentTrust.
        This step is optional — you can skip it and add it later.
      </p>

      {/* What is the bridge */}
      <div className="mb-5 rounded-xl bg-slate-50 border border-slate-200 p-4">
        <div className="flex items-start gap-3">
          <div className="text-2xl mt-0.5">🔌</div>
          <div>
            <div className="font-semibold text-slate-800 text-sm mb-1">When do you need the bridge?</div>
            <div className="text-xs text-slate-500 space-y-1">
              <p>• You have an internal system (school ERP, hospital HIS, accounting software) that AI should access</p>
              <p>• The system is behind your firewall and cannot be reached from the internet</p>
              <p>• You want AI to execute actions (not just answer questions) — e.g. book an appointment, approve an invoice</p>
              <p className="text-blue-600 font-medium">• If you only need the AI to answer questions from uploaded documents, skip this step</p>
            </div>
          </div>
        </div>
      </div>

      {/* Connection status */}
      <div className={`mb-5 flex items-center gap-3 rounded-xl border px-4 py-3 ${
        connected ? "border-green-200 bg-green-50" : "border-slate-200 bg-slate-50"
      }`}>
        <div className={`h-3 w-3 rounded-full ${connected ? "bg-green-500 animate-pulse" : "bg-slate-300"}`} />
        <div>
          <div className={`text-sm font-semibold ${connected ? "text-green-700" : "text-slate-600"}`}>
            {connected ? "Bridge connected!" : "Waiting for bridge connection…"}
          </div>
          <div className="text-xs text-slate-400">
            {connected ? "Your internal systems are reachable by AgentTrust" : "Start the bridge on your server to continue"}
          </div>
        </div>
      </div>

      {/* Docker command */}
      {config && (
        <div className="mb-5">
          <div className="flex items-center justify-between mb-1.5">
            <label className="text-sm font-medium text-slate-700">Run this on your internal server:</label>
            <button onClick={() => copy(config.docker_command, setCopied)}
              className="text-xs text-blue-600 hover:text-blue-700 font-medium">
              {copied ? "Copied!" : "Copy"}
            </button>
          </div>
          <pre className="bg-slate-900 text-green-400 text-xs rounded-xl p-4 overflow-x-auto whitespace-pre-wrap font-mono leading-relaxed">
            {config.docker_command}
          </pre>
          <p className="mt-2 text-xs text-slate-400">
            Replace <code className="bg-slate-100 px-1 rounded">your-internal-system</code> with your {industryLabel} URL and <code className="bg-slate-100 px-1 rounded">your-api-key</code> with its API key.
          </p>
        </div>
      )}

      {/* Bridge token */}
      {config?.bridge_token && (
        <div className="mb-5 rounded-xl border border-amber-200 bg-amber-50 p-4">
          <div className="flex items-start gap-2 mb-2">
            <span className="text-amber-600">⚠️</span>
            <div>
              <div className="text-sm font-semibold text-amber-800">Save your bridge token now</div>
              <div className="text-xs text-amber-700">{config.note}</div>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <code className="flex-1 rounded-lg bg-white border border-amber-200 px-3 py-2 text-xs font-mono text-slate-800 overflow-x-auto">
              {tokenSaved ? config.bridge_token : config.bridge_token.slice(0, 20) + "…"}
            </code>
            <button onClick={() => setTokenSaved(true)} className="text-xs rounded-lg bg-amber-200 text-amber-800 px-2 py-1 hover:bg-amber-300">Show</button>
            <button onClick={() => copy(config.bridge_token!, setTokenCopied)}
              className="text-xs rounded-lg bg-blue-600 text-white px-2 py-1 hover:bg-blue-700">
              {tokenCopied ? "Copied!" : "Copy"}
            </button>
          </div>
        </div>
      )}

      {/* Tool manifest download */}
      <div className="mb-5 rounded-xl border border-blue-100 bg-blue-50 p-4">
        <div className="flex items-start gap-3">
          <div className="text-xl">📄</div>
          <div className="flex-1">
            <div className="text-sm font-semibold text-blue-900 mb-1">No Swagger/OpenAPI? Use our tool manifest</div>
            <p className="text-xs text-blue-700 mb-3">
              PHP, .NET, and legacy systems often don&apos;t have an API spec. Download a starter manifest,
              fill in your endpoint paths, and serve it at <code className="bg-blue-100 px-1 rounded">/at-manifest.json</code> —
              the bridge will auto-discover your tools from it.
            </p>
            <a href={`/api/setup/tool-manifest/${industry}`}
              download={`at-manifest-${industry}.json`}
              className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-700">
              ⬇ Download {industryLabel} Manifest Template
            </a>
          </div>
        </div>
      </div>

      {/* How tool discovery works */}
      <details className="mb-5">
        <summary className="cursor-pointer text-sm text-slate-500 hover:text-slate-700 select-none">
          How does tool discovery work? ▾
        </summary>
        <div className="mt-3 rounded-xl bg-slate-50 border border-slate-200 p-4 text-xs text-slate-600 space-y-2">
          <p><strong>Automatic (Swagger/OpenAPI):</strong> If your system serves an OpenAPI spec at <code className="bg-white px-1 rounded">/openapi.json</code> or <code className="bg-white px-1 rounded">/swagger.json</code>, the bridge discovers all endpoints automatically.</p>
          <p><strong>Manual (Tool Manifest):</strong> Download and edit the template above. Place it at <code className="bg-white px-1 rounded">/at-manifest.json</code> on your system&apos;s web root. The bridge will find and parse it.</p>
          <p><strong>PHP example:</strong> Save the manifest as <code className="bg-white px-1 rounded">at-manifest.json</code> in your web root (e.g. <code className="bg-white px-1 rounded">public_html/at-manifest.json</code>).</p>
        </div>
      </details>

      <div className="flex gap-3">
        <button onClick={onBack} className="flex-1 rounded-xl border border-slate-300 py-2.5 text-sm font-medium hover:bg-slate-50">Back</button>
        <button onClick={onNext}
          className={`flex-1 rounded-xl py-2.5 text-sm font-semibold text-white ${
            connected ? "bg-green-600 hover:bg-green-700" : "bg-blue-600 hover:bg-blue-700"
          }`}>
          {connected ? "Bridge Connected — Continue →" : "Skip for now →"}
        </button>
      </div>
    </div>
  );
}

export default function SetupPage() {
  const router = useRouter();
  const [step, setStep] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [adminToken, setAdminToken] = useState<string | null>(null);

  useEffect(() => {
    const stored = localStorage.getItem("at_token");
    fetch("/api/setup/status")
      .then(r => r.json())
      .then(d => { if (d.setup_complete) router.replace(stored ? "/" : "/authentication"); })
      .catch(() => {});
  }, [router]);

  const [form, setForm] = useState({
    company_name: "",
    company_size: "medium",
    timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
    industry: "",
    llm_provider: "openai",
    openai_api_key: "",
    anthropic_api_key: "",
    ollama_base_url: "http://localhost:11434",
    admin_email: "",
    admin_password: "",
    confirm_password: "",
    apply_policy_templates: true,
  });

  function set(key: string, val: string | boolean) {
    setForm(f => ({ ...f, [key]: val }));
  }

  async function finish() {
    if (form.admin_password !== form.confirm_password) {
      setError("Passwords do not match");
      return;
    }
    setLoading(true);
    setError("");
    try {
      const res = await fetch("/api/setup/complete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          company_name: form.company_name,
          industry: form.industry,
          company_size: form.company_size,
          timezone: form.timezone,
          admin_email: form.admin_email,
          admin_password: form.admin_password,
          llm_provider: form.llm_provider,
          openai_api_key: form.openai_api_key || undefined,
          anthropic_api_key: form.anthropic_api_key || undefined,
          ollama_base_url: form.llm_provider === "ollama" ? form.ollama_base_url : undefined,
          apply_policy_templates: form.apply_policy_templates,
        }),
      });
      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail ?? "Setup failed");
      }
      // Auto-login so the Done step can redirect to dashboard without re-entering credentials
      try {
        const loginRes = await fetch("/api/auth/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ email: form.admin_email, password: form.admin_password }),
        });
        if (loginRes.ok) {
          const { access_token } = await loginRes.json();
          localStorage.setItem("at_token", access_token);
          setAdminToken(access_token);
        }
      } catch { /* non-fatal — user can log in manually */ }
      setStep(5); // Bridge & Tools step
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Setup failed");
    } finally {
      setLoading(false);
    }
  }

  const selectedProvider = LLM_PROVIDERS.find(p => p.id === form.llm_provider);

  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-50 to-blue-50 flex items-center justify-center p-6">
      <div className="w-full max-w-2xl rounded-2xl bg-white shadow-xl p-8">

        {/* Header */}
        <div className="flex items-center gap-3 mb-6">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-blue-600 text-white text-lg font-bold">A</div>
          <div>
            <h1 className="text-xl font-bold text-slate-900">AgentTrust Setup</h1>
            <p className="text-xs text-slate-500">Configure your AI governance platform</p>
          </div>
        </div>

        <StepIndicator current={step} />

        {/* Step 0 — Welcome */}
        {step === 0 && (
          <div>
            <h2 className="text-2xl font-bold text-slate-900 mb-2">Welcome to AgentTrust</h2>
            <p className="text-slate-600 mb-6">
              This wizard will configure your self-hosted AI governance platform in under 5 minutes.
              Your data stays entirely on your own servers — nothing leaves your infrastructure.
            </p>
            <div className="grid grid-cols-3 gap-4 mb-8">
              {[
                { icon: "🛡️", title: "Policy Engine",    desc: "Control what AI can and cannot do" },
                { icon: "📋", title: "Audit Trail",       desc: "Tamper-evident log of every AI action" },
                { icon: "✅", title: "Human Approvals",   desc: "Route risky actions for human sign-off" },
              ].map(f => (
                <div key={f.title} className="rounded-xl bg-slate-50 p-4 text-center">
                  <div className="text-2xl mb-2">{f.icon}</div>
                  <div className="text-sm font-semibold text-slate-700">{f.title}</div>
                  <div className="text-xs text-slate-500 mt-1">{f.desc}</div>
                </div>
              ))}
            </div>
            <button onClick={() => setStep(1)}
              className="w-full rounded-xl bg-blue-600 py-3 text-sm font-semibold text-white hover:bg-blue-700">
              Get Started →
            </button>
          </div>
        )}

        {/* Step 1 — Company */}
        {step === 1 && (
          <div>
            <h2 className="text-xl font-bold text-slate-900 mb-1">Your Organisation</h2>
            <p className="text-slate-500 text-sm mb-6">Basic details about your company.</p>
            <div className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">Company / Organisation Name *</label>
                <input value={form.company_name} onChange={e => set("company_name", e.target.value)}
                  placeholder="e.g. Greenfield High School" autoFocus
                  className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500" />
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">Organisation Size</label>
                <div className="grid grid-cols-3 gap-3">
                  {[["small","Small","1–50 people"],["medium","Medium","51–500 people"],["large","Large","500+ people"]].map(([v,l,d]) => (
                    <button key={v} onClick={() => set("company_size", v)}
                      className={`rounded-lg border p-3 text-left text-sm transition-colors ${
                        form.company_size === v ? "border-blue-500 bg-blue-50" : "border-slate-200 hover:border-slate-300"
                      }`}>
                      <div className="font-medium text-slate-800">{l}</div>
                      <div className="text-xs text-slate-500">{d}</div>
                    </button>
                  ))}
                </div>
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">Timezone</label>
                <input value={form.timezone} onChange={e => set("timezone", e.target.value)}
                  placeholder="UTC"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500" />
                <p className="mt-1 text-xs text-slate-400">Auto-detected: {form.timezone}</p>
              </div>
            </div>
            <div className="flex gap-3 mt-6">
              <button onClick={() => setStep(0)} className="flex-1 rounded-xl border border-slate-300 py-2.5 text-sm font-medium hover:bg-slate-50">Back</button>
              <button onClick={() => setStep(2)} disabled={!form.company_name.trim()}
                className="flex-1 rounded-xl bg-blue-600 py-2.5 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-40">
                Continue →
              </button>
            </div>
          </div>
        )}

        {/* Step 2 — Industry */}
        {step === 2 && (
          <div>
            <h2 className="text-xl font-bold text-slate-900 mb-1">Your Industry</h2>
            <p className="text-slate-500 text-sm mb-6">
              AgentTrust will pre-configure AI policies suited to your sector. You can change these anytime.
            </p>
            <div className="grid grid-cols-1 gap-3 mb-6">
              {INDUSTRIES.map(ind => (
                <button key={ind.id} onClick={() => set("industry", ind.id)}
                  className={`flex items-center gap-4 rounded-xl border p-4 text-left transition-colors ${
                    form.industry === ind.id ? "border-blue-500 bg-blue-50" : "border-slate-200 hover:border-slate-300"
                  }`}>
                  <span className="text-3xl">{ind.icon}</span>
                  <div>
                    <div className="font-semibold text-slate-800">{ind.label}</div>
                    <div className="text-sm text-slate-500">{ind.desc}</div>
                  </div>
                  {form.industry === ind.id && <span className="ml-auto text-blue-600 font-bold text-lg">✓</span>}
                </button>
              ))}
            </div>
            {form.industry && (
              <div className="mb-4 flex items-center gap-2 rounded-lg bg-green-50 border border-green-200 px-3 py-2 text-sm text-green-700">
                <span>✓</span>
                <span>Policies for <strong>{INDUSTRIES.find(i => i.id === form.industry)?.label}</strong> will be automatically configured</span>
              </div>
            )}
            <div className="flex gap-3">
              <button onClick={() => setStep(1)} className="flex-1 rounded-xl border border-slate-300 py-2.5 text-sm font-medium hover:bg-slate-50">Back</button>
              <button onClick={() => setStep(3)} disabled={!form.industry}
                className="flex-1 rounded-xl bg-blue-600 py-2.5 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-40">
                Continue →
              </button>
            </div>
          </div>
        )}

        {/* Step 3 — AI Provider */}
        {step === 3 && (
          <div>
            <h2 className="text-xl font-bold text-slate-900 mb-1">AI Provider</h2>
            <p className="text-slate-500 text-sm mb-6">
              Choose which AI engine powers your governance platform. All processing stays on your infrastructure.
            </p>
            <div className="grid grid-cols-1 gap-3 mb-5">
              {LLM_PROVIDERS.map(p => (
                <button key={p.id} onClick={() => set("llm_provider", p.id)}
                  className={`flex items-start gap-4 rounded-xl border p-4 text-left transition-colors ${
                    form.llm_provider === p.id ? "border-blue-500 bg-blue-50" : "border-slate-200 hover:border-slate-300"
                  }`}>
                  <div className="flex-1">
                    <div className="font-semibold text-slate-800">{p.label}</div>
                    <div className="text-sm text-slate-500">{p.desc}</div>
                  </div>
                  {form.llm_provider === p.id && <span className="text-blue-600 font-bold text-lg">✓</span>}
                </button>
              ))}
            </div>
            {/* Dynamic key input based on provider */}
            {form.llm_provider === "openai" && (
              <div className="mb-4">
                <label className="block text-sm font-medium text-slate-700 mb-1">OpenAI API Key</label>
                <input type="password" value={form.openai_api_key} onChange={e => set("openai_api_key", e.target.value)}
                  placeholder="sk-..."
                  className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-blue-500" />
                <p className="mt-1 text-xs text-slate-400">Stored only in your .env — never sent anywhere</p>
              </div>
            )}
            {form.llm_provider === "anthropic" && (
              <div className="mb-4">
                <label className="block text-sm font-medium text-slate-700 mb-1">Anthropic API Key</label>
                <input type="password" value={form.anthropic_api_key} onChange={e => set("anthropic_api_key", e.target.value)}
                  placeholder="sk-ant-..."
                  className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-blue-500" />
              </div>
            )}
            {form.llm_provider === "ollama" && (
              <div className="mb-4">
                <label className="block text-sm font-medium text-slate-700 mb-1">Ollama Server URL</label>
                <input value={form.ollama_base_url} onChange={e => set("ollama_base_url", e.target.value)}
                  placeholder="http://localhost:11434"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-blue-500" />
                <p className="mt-1 text-xs text-slate-400">Fully local — no internet connection required</p>
              </div>
            )}
            {form.llm_provider === "azure_openai" && (
              <div className="mb-4 rounded-lg bg-amber-50 border border-amber-200 p-3 text-sm text-amber-800">
                Azure OpenAI requires additional configuration. After setup completes, edit your <code className="font-mono bg-amber-100 px-1 rounded">.env</code> file to add <code className="font-mono bg-amber-100 px-1 rounded">AZURE_OPENAI_API_KEY</code>, <code className="font-mono bg-amber-100 px-1 rounded">AZURE_OPENAI_ENDPOINT</code>, and <code className="font-mono bg-amber-100 px-1 rounded">AZURE_OPENAI_DEPLOYMENT</code>.
              </div>
            )}
            <div className="flex gap-3">
              <button onClick={() => setStep(2)} className="flex-1 rounded-xl border border-slate-300 py-2.5 text-sm font-medium hover:bg-slate-50">Back</button>
              <button onClick={() => setStep(4)}
                className="flex-1 rounded-xl bg-blue-600 py-2.5 text-sm font-semibold text-white hover:bg-blue-700">
                Continue →
              </button>
            </div>
          </div>
        )}

        {/* Step 4 — Admin account */}
        {step === 4 && (
          <div>
            <h2 className="text-xl font-bold text-slate-900 mb-1">Admin Account</h2>
            <p className="text-slate-500 text-sm mb-6">Create the administrator account for this installation.</p>
            <div className="space-y-4 mb-5">
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">Admin Email *</label>
                <input type="email" value={form.admin_email} onChange={e => set("admin_email", e.target.value)}
                  placeholder="admin@yourcompany.com" autoFocus
                  className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500" />
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">Password *</label>
                <input type="password" value={form.admin_password} onChange={e => set("admin_password", e.target.value)}
                  placeholder="Minimum 8 characters"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500" />
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">Confirm Password *</label>
                <input type="password" value={form.confirm_password} onChange={e => set("confirm_password", e.target.value)}
                  placeholder="Repeat password"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500" />
              </div>
              <label className="flex items-start gap-3 cursor-pointer">
                <input type="checkbox" checked={form.apply_policy_templates}
                  onChange={e => set("apply_policy_templates", e.target.checked)}
                  className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600" />
                <div>
                  <div className="text-sm font-medium text-slate-700">Apply industry policy templates</div>
                  <div className="text-xs text-slate-500">Pre-configure AI policies for {INDUSTRIES.find(i => i.id === form.industry)?.label ?? "your industry"}</div>
                </div>
              </label>
            </div>
            {error && <p className="mb-3 rounded-lg bg-red-50 border border-red-200 px-3 py-2 text-sm text-red-700">{error}</p>}
            <div className="flex gap-3">
              <button onClick={() => setStep(3)} className="flex-1 rounded-xl border border-slate-300 py-2.5 text-sm font-medium hover:bg-slate-50">Back</button>
              <button onClick={finish}
                disabled={loading || !form.admin_email || !form.admin_password || form.admin_password.length < 8}
                className="flex-1 rounded-xl bg-blue-600 py-2.5 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-40">
                {loading ? "Setting up…" : "Complete Setup →"}
              </button>
            </div>
          </div>
        )}

        {/* Step 5 — Bridge & Tools */}
        {step === 5 && (
          <BridgeStep
            industry={form.industry || "general"}
            onNext={() => setStep(6)}
            onBack={() => setStep(4)}
          />
        )}

        {/* Step 6 — Done */}
        {step === 6 && (
          <div className="text-center">
            <div className="text-6xl mb-4">🎉</div>
            <h2 className="text-2xl font-bold text-slate-900 mb-2">You&apos;re all set!</h2>
            <p className="text-slate-600 mb-2">
              <strong>{form.company_name}</strong> is now running on AgentTrust.
            </p>
            <p className="text-slate-500 text-sm mb-8">
              {form.apply_policy_templates
                ? `${INDUSTRIES.find(i => i.id === form.industry)?.label} policies have been pre-configured. `
                : ""}
              Log in with your admin account to get started.
            </p>
            <div className="grid grid-cols-2 gap-3 text-sm mb-8">
              {[
                { icon: "🔌", label: "Connect your data",    desc: "Link your existing systems" },
                { icon: "💬", label: "Ask AI",               desc: "Query your data with AI" },
                { icon: "🛡️", label: "Review policies",      desc: "Adjust AI rules for your team" },
                { icon: "👥", label: "Invite your team",     desc: "Add staff and set their roles" },
              ].map(n => (
                <div key={n.label} className="rounded-xl bg-slate-50 p-3 text-left">
                  <div className="text-xl mb-1">{n.icon}</div>
                  <div className="font-medium text-slate-700 text-xs">{n.label}</div>
                  <div className="text-xs text-slate-400">{n.desc}</div>
                </div>
              ))}
            </div>
            <button onClick={() => router.push("/")}
              className="w-full rounded-xl bg-blue-600 py-3 text-sm font-semibold text-white hover:bg-blue-700">
              {adminToken ? "Go to Dashboard →" : "Go to Login →"}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

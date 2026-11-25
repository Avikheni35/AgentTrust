{{/*
Expand the name of the chart.
*/}}
{{- define "agenttrust.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Create a default fully qualified app name.
*/}}
{{- define "agenttrust.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{/*
Common labels
*/}}
{{- define "agenttrust.labels" -}}
helm.sh/chart: {{ include "agenttrust.chart" . }}
{{ include "agenttrust.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{- define "agenttrust.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "agenttrust.selectorLabels" -}}
app.kubernetes.io/name: {{ include "agenttrust.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/*
PostgreSQL connection URL — uses subchart service or override
*/}}
{{- define "agenttrust.databaseUrl" -}}
{{- if .Values.backend.secrets.databaseUrl }}
{{- .Values.backend.secrets.databaseUrl }}
{{- else }}
{{- $host := printf "%s-postgresql" (include "agenttrust.fullname" .) }}
{{- printf "postgresql+asyncpg://%s:%s@%s:5432/%s" .Values.postgresql.auth.username .Values.postgresql.auth.password $host .Values.postgresql.auth.database }}
{{- end }}
{{- end }}

{{/*
Redis URL — uses subchart service or override
*/}}
{{- define "agenttrust.redisUrl" -}}
{{- if .Values.backend.secrets.redisUrl }}
{{- .Values.backend.secrets.redisUrl }}
{{- else }}
{{- $host := printf "%s-redis-master" (include "agenttrust.fullname" .) }}
{{- printf "redis://%s:6379/0" $host }}
{{- end }}
{{- end }}

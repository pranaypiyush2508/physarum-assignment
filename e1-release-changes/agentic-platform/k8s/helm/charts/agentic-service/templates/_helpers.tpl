{{- define "app.name" -}}
{{- .Release.Name }}
{{- end }}

{{- define "app.namespace" -}}
{{- .Release.Namespace }}
{{- end }}

{{- define "app.image" -}}
{{- $config := ((lookup "v1" "ConfigMap" .Release.Namespace "agentic-platform-config").data | default dict) -}}
{{- $repo := printf "%s.dkr.ecr.%s.amazonaws.com/%s" (required "missing AWS account" (default .Values.aws.account $config.AWS_ACCOUNT_ID)) (required "missing AWS region" (default .Values.aws.region $config.AWS_DEFAULT_REGION)) .Values.image.repository -}}
{{- if .Values.image.digest -}}
{{- if not (regexMatch "^sha256:[a-f0-9]{64}$" .Values.image.digest) -}}{{ fail "invalid image digest" }}{{- end -}}
{{- printf "%s@%s" (default $repo .Values.image.releaseRepository) .Values.image.digest -}}
{{- else -}}
{{- printf "%s:%s" $repo .Values.image.tag -}}
{{- end -}}
{{- end }}

{{- define "app.irsaRoleArn" -}}
{{- if .Values.serviceAccount.irsaConfigKey -}}
{{- index ((lookup "v1" "ConfigMap" .Release.Namespace "agentic-platform-config").data | default dict) .Values.serviceAccount.irsaConfigKey -}}
{{- end -}}
{{- end }}

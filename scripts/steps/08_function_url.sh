#!/usr/bin/env bash
#
# 08_function_url.sh — Lambda Function URL: give the function an HTTPS endpoint.
#
# FUNCTION_URL_AUTH_TYPE=NONE (default)  : anyone on the internet can call it. Acceptable only
#                                          because the stack of this study project lives for minutes.
# FUNCTION_URL_AUTH_TYPE=AWS_IAM         : only requests signed with AWS credentials are accepted.
#
# Safe to re-run: it creates the URL if missing, switches its auth type if it changed,
# and keeps the permissions in sync with the chosen auth type.

source "$(dirname "${BASH_SOURCE[0]}")/../common/config.sh"

# ---- Helpers for the resource-based policy --------------------------------------
# Adds a statement to the function's resource-based policy, unless it already exists.
add_permission_if_missing() {
  local statement_id="$1"; shift
  if aws lambda get-policy --function-name "$LAMBDA_FUNCTION_NAME" \
       --query Policy --output text 2>/dev/null | grep -q "$statement_id"; then
    echo "    Permission ${statement_id} already exists, skipping."
  else
    aws lambda add-permission \
      --function-name "$LAMBDA_FUNCTION_NAME" \
      --statement-id "$statement_id" "$@" >/dev/null
  fi
}

# Removes a statement from the resource-based policy, if it is there.
remove_permission_if_present() {
  local statement_id="$1"
  if aws lambda get-policy --function-name "$LAMBDA_FUNCTION_NAME" \
       --query Policy --output text 2>/dev/null | grep -q "$statement_id"; then
    aws lambda remove-permission \
      --function-name "$LAMBDA_FUNCTION_NAME" \
      --statement-id "$statement_id"
  fi
}

# ---- Create the URL or update its auth type ----------------------------------
echo "==> [URL] Ensuring function URL exists (auth type: ${FUNCTION_URL_AUTH_TYPE})"

if aws lambda get-function-url-config --function-name "$LAMBDA_FUNCTION_NAME" >/dev/null 2>&1; then
  # The URL already exists: read its current auth type and update it only if it differs.
  CURRENT_AUTH_TYPE="$(aws lambda get-function-url-config \
    --function-name "$LAMBDA_FUNCTION_NAME" --query AuthType --output text)"

  if [ "$CURRENT_AUTH_TYPE" != "$FUNCTION_URL_AUTH_TYPE" ]; then
    echo "    Changing auth type: ${CURRENT_AUTH_TYPE} -> ${FUNCTION_URL_AUTH_TYPE}"
    aws lambda update-function-url-config \
      --function-name "$LAMBDA_FUNCTION_NAME" \
      --auth-type "$FUNCTION_URL_AUTH_TYPE" >/dev/null
  else
    echo "    Auth type is already ${FUNCTION_URL_AUTH_TYPE}."
  fi

else
  # create-function-url-config: creates a dedicated https://<id>.lambda-url.<region>.on.aws address.
  aws lambda create-function-url-config \
    --function-name "$LAMBDA_FUNCTION_NAME" \
    --auth-type "$FUNCTION_URL_AUTH_TYPE" >/dev/null
fi

# ---- Permissions that match the auth type ------------------------------------
if [ "$FUNCTION_URL_AUTH_TYPE" = "NONE" ]; then
  # Public URL: the resource-based policy must explicitly allow everyone.
  # When set up through the CLI, BOTH statements are required, added separately.

  # Allows anyone ("*") to call the function URL (only while the URL's auth type is NONE).
  add_permission_if_missing UrlPolicyInvokeURL \
    --action lambda:InvokeFunctionUrl \
    --principal "*" \
    --function-url-auth-type NONE

  # Allows anyone to invoke the function, but only when the call comes through the function URL.
  add_permission_if_missing UrlPolicyInvokeFunction \
    --action lambda:InvokeFunction \
    --principal "*" \
    --invoked-via-function-url
else
  # Private URL: make sure no public-access statements are left over from a previous NONE setup.
  remove_permission_if_present UrlPolicyInvokeURL
  remove_permission_if_present UrlPolicyInvokeFunction
fi

# ---- Print the URL ------------------------------------------------------------
# Read the URL back so we can show it. --query picks one field; --output text removes the JSON quotes.
FUNCTION_URL="$(aws lambda get-function-url-config \
  --function-name "$LAMBDA_FUNCTION_NAME" \
  --query FunctionUrl --output text)"

echo "==> [URL] Done: ${FUNCTION_URL}"
if [ "$FUNCTION_URL_AUTH_TYPE" = "NONE" ]; then
  echo "    Try it from any computer (the URL is public until destroy):"
  echo "    curl -X POST '${FUNCTION_URL}' -H 'Content-Type: application/json' -d '{\"features\": [1.0, 2.0, 3.0, 4.0]}'"
else
  echo "    The URL is private (AWS_IAM). Call it with AWS credentials of this account:"
  echo "    aws lambda invoke --function-name ${LAMBDA_FUNCTION_NAME} --cli-binary-format raw-in-base64-out --payload '{\"body\": \"{\\\"features\\\": [1.0, 2.0, 3.0, 4.0]}\"}' response.json"
fi
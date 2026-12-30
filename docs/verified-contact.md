# Verified service-request contact (opt-in)
This route is a read-only, separately credentialed integration for server-side callers. No existing connector or service-request response payload is modified.

- Keep `ARCOM_ENABLE_VERIFIED_CONTACT` unset or false until an authorized server connection and run-only access are verified.
- Set a unique, random, ASCII secret of at least 32 characters as `ARCOM_VERIFIED_CONTACT_API_KEY` on the existing service. Do not use the shared `ARCOM_WRAPPER_API_KEY`, source API key, or a user password. Keep the secret in the hosting secret store and the restricted integration connection. Do not commit, log or send it in messages.
- Configure a distinct server-side connector with one GET operation, `/service-requests/{serviceRequestId}/verified-contact`. Authenticate using the dedicated key in `X-ARCOM-API-Key`. The dedicated key cannot authorize existing routes and the shared key cannot authorize this route.
- The endpoint requires the exact linked source service request and returns one candidate only if its source identity and single distinct number are verified. Multiple distinct, malformed, missing, ambiguous or mismatched values are not a candidate. Response is no-store. This verifies source linkage, not real-world ownership.
- Apply the feature flag only after validating limited authorized caller access, secure action inputs/outputs, no raw-phone diagnostics, and a conditional, blank-only native mapping. If access is uncertain leave the route disabled.
- No notification, payment, visit, assignment, service request or material write is made to the source. Never interpret historical assignment completion as proof of a native visit.

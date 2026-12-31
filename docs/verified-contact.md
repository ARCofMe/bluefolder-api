# Verified service-request contact (opt-in, shared wrapper key)

This candidate uses the existing `ARCOM_WRAPPER_API_KEY` for the read-only
verified-contact route. It does not require a second Power Platform connection
or a second server secret. No deployment or enablement is implied.

- Keep `ARCOM_ENABLE_SHARED_KEY_VERIFIED_CONTACT` unset or false until the existing
  connection's access and the blank-only Dataverse mapping are reviewed.
  Both this flag and `ARCOM_ENABLE_VERIFIED_CONTACT` must be true to enable the route.
- The route requires the configured wrapper key to be ASCII and at least 32
  characters. Missing or weak configuration fails closed even when legacy
  routes allow unauthenticated local development.
- The shared key now authorizes this route as well as existing wrapper routes.
  Every holder of that key can request a linked phone candidate when enabled.
  Review connection and run-only access before enabling the flag.
- The existing connector can add a single GET operation for
  `/service-requests/{serviceRequestId}/verified-contact`. Protect flow
  inputs/outputs and do not log raw phone numbers.
- Only an exact source-linked request with one verified candidate returns a
  phone. Ambiguous, malformed and mismatched source values remain rejected.
  Responses are no-store. This verifies source linkage, not real-world ownership.
- Do not overwrite an existing customer phone. Do not write to BlueFolder.

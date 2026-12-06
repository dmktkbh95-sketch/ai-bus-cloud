# HARU Android voice-to-AWS review

Base: c982acf7f40e7677e591174e6c5a9f8cd29e0028, unchanged Base44 source archive SHA-256 80c8bdebadcfd6ab290a72c62ae06f068f30090727d87a3a763d061ac9933aee. Workflow applies the patch in a separate extraction and registers the native bridge in the Android wrapper. No build trigger on the review branch.

Tap microphone: one on-device Korean speech recognition session. A final transcript enters the existing authenticated HARU chat path, without attachments, automation mode, job creation or approval requests. Partial results/audio not uploaded. No automatic retry; unconfirmed requests retain editable text. Device needs Android 12+ and installed compatible offline Korean recognizer. Existing HTTPS application session is used, not AWS IAM credentials. No change to server publishing, approval or design.

Checked: 12 JS tests including 4 new tests; Android wrapper registration fixture applied twice without duplication. Android APK, live microphone, and authenticated AWS round trip remain unverified. Release gate: send one synthetic intake phrase from Galaxy; correlate one POST /api/chat with HARU receipt, verify /approve and /run 0, test mic denial, network loss and exactly one attempt. Do not treat a mock as an AWS connection.

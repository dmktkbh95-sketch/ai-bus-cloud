# HARU multi-site handoff implementation plan

Goal: Add a chat affordance and local mock workflow for choosing a site and returning to the same pending action.
Base: PR 81 at 49fd5f09a34c31b8a1eb6d69f06ff7e2cbd18411.
- [x] Add Node tests for both sites, wrong provider/task, replay, cancel and expiration; run red.
- [x] Implement an isolated browser state reducer. No external URLs or network, no account credentials, no calls to the production approval API.
- [x] Add an explicitly labeled demo screen opened from chat; use the same controls for both sites and separate mock authorization from preview. Test the page wiring.
- [x] Run focused tests and syntax validation, review the diff, prepare for a new draft branch.

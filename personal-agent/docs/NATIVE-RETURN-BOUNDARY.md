# HARU native return boundary

This is an adapter contract tested with a fake Capacitor App plugin. It is not registered by the APK, does not open an external site, and is not evidence of production authentication. The local browser demo is unchanged.

- In the future use the Capacitor 6 [Browser](https://capacitorjs.com/docs/v6/apis/browser) for the chosen service's own login, and [App](https://capacitorjs.com/docs/v6/apis/app) for warm and cold return events.
- The exact expected HTTPS return link must be served by a verified Android App Links domain controlled by the operator. Do not reuse the telemetry host or an arbitrary URL. The link contains no auth flag, credentials, token or operation ID.
- Returning can only refresh pending status from the authenticated backend. The backend, not URL parameters or the plugin, must verify any provider authorization and bind it to the original user and task. Existing approval still gates application, purchase, and visibility changes.
- Before wiring the Android manifest, verify the controlled domain, APK signing fingerprint, and linkage with a mock endpoint on a physical device.

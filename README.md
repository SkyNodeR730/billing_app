# Billing App

Frappe v15 / ERPNext v15 app for subscription billing notifications, grace-period countdown alerts, and desk access control.

## Features

- Single DocType **Billing App Settings** for configuring subscription start/end dates, grace period days, notification text, and banner image.
- Guest-safe `billing_app.api.get_billing_state` endpoint and esbuild asset bundles (`billing_popup.bundle.js` and `billing_popup.bundle.css`).
- Guarded `on_login` (`validate_login_access`) and `before_request` (`enforce_subscription_redirect`) hooks safe during `install-app`, `migrate`, and `bench update`.
- Dedicated `/billing-page` status route.

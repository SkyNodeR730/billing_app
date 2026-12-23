app_name = "billing_app"
app_title = "Billing App"
app_publisher = "Administrator"
app_description = "Custom Subscription Billing Countdown"
app_email = "admin@example.com"
app_license = "mit"

# Include on public web routes (including /login)
web_include_css = ["billing_popup.bundle.css"]
web_include_js = ["billing_popup.bundle.js"]

# Include on desk (after login)
app_include_css = ["billing_popup.bundle.css"]
app_include_js = ["billing_popup.bundle.js"]

# Inject billing state into website/login Jinja context
update_website_context = ["billing_app.api.inject_billing_website_context"]

# Restrict Billing App Settings access strictly to Administrator
has_permission = {
    "Billing App Settings": "billing_app.api.has_billing_settings_permission",
}

# Called after credential verification — blocks non-Administrator logins when expired/locked
on_login = ["billing_app.api.validate_login_access"]

# Called before every web request — blocks non-Administrator login POSTs and redirects active sessions
before_request = ["billing_app.api.enforce_subscription_redirect"]

# Auto-setup default settings after installation
after_install = "billing_app.install.after_install"

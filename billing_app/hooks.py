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

# Restrict Billing App Settings access strictly to Administrator
has_permission = {
    "Billing App Settings": "billing_app.api.has_billing_settings_permission",
}

# Called after a successful login — blocks non-Administrator logins when expired
on_login = ["billing_app.api.validate_login_access"]

# Called before every web request — blocks/redirects non-Administrator sessions when expired
before_request = ["billing_app.api.enforce_subscription_redirect"]

# Auto-setup default settings after installation
after_install = "billing_app.install.after_install"

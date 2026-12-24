app_name = "billing_app"
app_title = "Billing App"
app_publisher = "Administrator"
app_description = "Custom Subscription Billing Countdown"
app_email = "admin@example.com"
app_license = "mit"

# Include on public web routes (including /login)
web_include_css = ["/assets/billing_app/css/billing_popup.css"]
web_include_js = ["/assets/billing_app/js/billing_popup.js"]

# Include on desk (after login)
app_include_css = ["/assets/billing_app/css/billing_popup.css"]
app_include_js = ["/assets/billing_app/js/billing_popup.js"]

# Called after a successful login — blocks non-Administrator users when expired
on_login = ["billing_app.api.validate_login_access"]

# Called before every web request — blocks non-Administrator login POSTs and redirects expired sessions
before_request = ["billing_app.api.enforce_subscription_redirect"]

# Auto-setup default settings after installation
after_install = "billing_app.install.after_install"

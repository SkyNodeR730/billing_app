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

# Called after a successful login — blocks expired non-admin users
on_login = ["billing_app.api.check_subscription_on_login"]

# Called before every web request — redirects to /billing-page during lockout
before_request = ["billing_app.api.intercept_web_request"]

# Auto-setup default settings after installation
after_install = "billing_app.install.after_install"

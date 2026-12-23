app_name = "billing_app"
app_title = "Billing App"
app_publisher = "Administrator"
app_description = "Custom Subscription Billing Countdown"
app_email = "admin@example.com"
app_license = "mit"

# Load built bundles and classic asset fallbacks so popups appear on both built and unbuilt benches
web_include_css = ["billing_popup.bundle.css", "/assets/billing_app/css/billing_popup.css"]
web_include_js = ["billing_popup.bundle.js", "/assets/billing_app/js/billing_popup.js"]

app_include_css = ["billing_popup.bundle.css", "/assets/billing_app/css/billing_popup.css"]
app_include_js = ["billing_popup.bundle.js", "/assets/billing_app/js/billing_popup.js"]

# Called after credential verification — blocks non-Administrator users after end date
on_login = ["billing_app.api.check_subscription_on_login"]

# Called before every web request — blocks non-Administrator logins and redirects active sessions
before_request = ["billing_app.api.intercept_web_request"]

# Auto-setup default settings after installation
after_install = "billing_app.install.after_install"

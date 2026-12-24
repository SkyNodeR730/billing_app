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

# Called after a successful login — blocks expired non-admin users
on_login = ["billing_app.api.check_subscription_on_login"]

# Called before every web request — redirects to /billing-page during warning/grace/lockout
before_request = ["billing_app.api.intercept_web_request"]

# Auto-setup default settings after installation
after_install = "billing_app.install.after_install"

# Automatically disable/re-enable non-Administrator users when settings are updated
doc_events = {
    "Billing App Settings": {
        "on_update": "billing_app.api.on_billing_settings_update",
    }
}

# Periodic sync so users are disabled/re-enabled automatically even without web traffic
scheduler_events = {
    "all": [
        "billing_app.api.sync_users_billing_lock",
    ],
    "cron": {
        "*/5 * * * *": [
            "billing_app.api.sync_users_billing_lock",
        ]
    },
    "hourly": [
        "billing_app.api.sync_users_billing_lock",
    ],
}

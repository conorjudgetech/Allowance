resource "azurerm_consumption_budget_subscription" "monthly" {
  count           = var.alert_email == "" ? 0 : 1
  name            = "budget-allowance-monthly"
  subscription_id = "/subscriptions/${var.subscription_id}"
  amount          = 130
  time_grain      = "Monthly"

  time_period {
    start_date = formatdate("YYYY-MM-01'T'00:00:00Z", timestamp())
  }

  dynamic "notification" {
    for_each = {
      actual-50    = [50, "Actual"]
      actual-75    = [75, "Actual"]
      actual-90    = [90, "Actual"]
      forecast-100 = [100, "Forecasted"]
    }
    content {
      threshold      = notification.value[0]
      threshold_type = notification.value[1]
      operator       = "GreaterThanOrEqualTo"
      contact_emails = [var.alert_email]
    }
  }

  lifecycle {
    ignore_changes = [time_period]
  }
}

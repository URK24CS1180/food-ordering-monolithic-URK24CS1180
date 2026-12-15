// Client-side UI enhancements for FoodDash Monolithic Flask Application

function fillDemoLogin(identifier, password) {
  const idInput = document.getElementById("login-identifier");
  const pwInput = document.getElementById("login-password");
  if (idInput && pwInput) {
    idInput.value = identifier;
    pwInput.value = password;
    idInput.focus();
  }
}

async function refreshOrderStatus(orderNumber) {
  const statusEl = document.getElementById("live-order-status");
  const paymentEl = document.getElementById("live-payment-status");
  const deliveryEl = document.getElementById("live-delivery-status");
  const driverEl = document.getElementById("live-driver-name");
  const btn = document.getElementById("refresh-tracking-btn");

  if (btn) btn.textContent = "Checking...";
  try {
    const res = await fetch(`/api/orders/${encodeURIComponent(orderNumber)}/status`);
    if (!res.ok) return;
    const data = await res.json();
    if (statusEl) statusEl.textContent = data.status;
    if (paymentEl && data.payment_status) paymentEl.textContent = data.payment_status;
    if (deliveryEl && data.delivery_status) deliveryEl.textContent = data.delivery_status;
    if (driverEl && data.driver_name) driverEl.textContent = data.driver_name;
  } catch (err) {
    console.error("Failed to refresh order status:", err);
  } finally {
    if (btn) btn.textContent = "Refresh Live Status";
  }
}

document.addEventListener("DOMContentLoaded", () => {
  // Auto-dismiss flash alerts after 6 seconds
  setTimeout(() => {
    document.querySelectorAll(".alert[data-auto-dismiss='true']").forEach((el) => {
      el.style.opacity = "0";
      el.style.transition = "opacity 0.3s ease";
      setTimeout(() => el.remove(), 300);
    });
  }, 6000);
});

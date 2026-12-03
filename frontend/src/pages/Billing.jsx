import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Ban, CheckCircle2, CreditCard, FlaskConical, IndianRupee, Plus, ReceiptText, Wallet } from "lucide-react";

import AppShell from "../components/AppShell";
import StatCard from "../components/StatCard";
import StatusBadge from "../components/StatusBadge";
import { get, post } from "../lib/api";

const CHECKOUT = "https://checkout.razorpay.com/v1/checkout.js";
const MODES = {
  "razorpay-test": ["Razorpay test mode: no real money", "success"],
  simulator: ["Simulated payments: Razorpay is not connected", "warning"],
  refused: ["Live key found: payments are off", "danger"],
  off: ["Payments are not set up", "neutral"],
};
const TONE = { paid: "success", unpaid: "warning", void: "neutral" };
const rupees = (n) => `₹${Number(n).toLocaleString("en-IN", { minimumFractionDigits: 2 })}`;

let loading = null;
function loadCheckout() {
  if (window.Razorpay) return Promise.resolve();
  loading ||= new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = CHECKOUT;
    script.onload = resolve;
    script.onerror = () => {
      loading = null;
      script.remove();
      reject(new Error("Razorpay's payment window could not be loaded. Check the internet connection."));
    };
    document.body.appendChild(script);
  });
  return loading;
}

function Billing() {
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [form, setForm] = useState({ patient_id: "", description: "", amount_inr: "" });
  const [simulated, setSimulated] = useState(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const load = () => get("/billing").then(setData).catch((e) => setError(e.message));

  useEffect(() => {
    if (localStorage.getItem("role") !== "receptionist") {
      navigate("/");
      return;
    }
    load();
  }, []);

  /** Runs one action, shows what went wrong, and reads the list again. */
  const run = async (action) => {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await action();
    } catch (e) {
      setError(e.message);
    } finally {
      await load();
      setBusy(false);
    }
  };

  const create = (event) => {
    event.preventDefault();
    run(async () => {
      const made = await post("/billing/invoices", { ...form, amount_inr: Number(form.amount_inr) });
      setMessage(`Invoice ${made.invoice_id} was made.`);
      setForm({ patient_id: "", description: "", amount_inr: "" });
    });
  };

  const pay = (invoice) => run(async () => {
    const order = await post(`/billing/invoices/${invoice.invoice_id}/pay`);
    if (order.provider === "simulator") {
      setSimulated({ order, invoice });
      return;
    }
    await loadCheckout();
    const window_ = new window.Razorpay({
      key: order.key_id, order_id: order.order_id, amount: order.amount_paise, currency: order.currency,
      name: "MediLink (test)", description: order.description, theme: { color: "#087b70" },
      handler: (r) => run(async () => {
        await post("/billing/verify", {
          razorpay_order_id: r.razorpay_order_id, razorpay_payment_id: r.razorpay_payment_id, razorpay_signature: r.razorpay_signature,
        });
        setMessage(`Invoice ${invoice.invoice_id} is paid. Razorpay confirmed the test payment.`);
      }),
      modal: { ondismiss: () => setMessage("The payment window was closed. Nothing was paid.") },
    });
    window_.on("payment.failed", (r) => setError(r.error?.description || "The payment failed."));
    window_.open();
  });

  const simulate = (succeed) => {
    const { order, invoice } = simulated;
    setSimulated(null);
    run(async () => {
      await post("/billing/simulate", { order_id: order.order_id, succeed });
      setMessage(succeed ? `Invoice ${invoice.invoice_id} is paid (simulated).` : "The simulated payment failed. The invoice is still unpaid.");
    });
  };

  const [modeText, modeTone] = MODES[data?.mode] || ["Loading", "neutral"];
  const canPay = data?.mode === "razorpay-test" || data?.mode === "simulator";

  return (
    <AppShell>
      <section className="dashboard-hero">
        <div>
          <div className="eyebrow-row">
            <span className="eyebrow">BILLING</span>
            <StatusBadge tone={modeTone}>{modeText}</StatusBadge>
          </div>
          <h1>Billing</h1>
          <p>Invoices and payments. Agents can propose an invoice, but only a person can take a payment.</p>
        </div>
      </section>

      {error && <div className="error-banner">{error}</div>}
      {message && <div className="ok-banner"><CheckCircle2 size={16} /> {message}</div>}

      {data && (
        <section className="stats-grid billing-stats">
          <StatCard label="STILL OWED" value={rupees(data.owed_inr)} icon={<Wallet size={21} />}
            subtitle={`${data.invoices.filter((i) => i.status === "unpaid").length} unpaid invoices`} />
          <StatCard label="PAID" value={rupees(data.paid_inr)} icon={<IndianRupee size={21} />}
            subtitle={`${data.invoices.filter((i) => i.status === "paid").length} paid invoices`} footer="Test money only" />
        </section>
      )}

      <form className="data-card review-form" onSubmit={create}>
        <label>
          Patient
          <select required value={form.patient_id} onChange={(e) => setForm({ ...form, patient_id: e.target.value })}>
            <option value="">Choose</option>
            {data?.patients.map((p) => <option key={p.id} value={p.id}>{p.name} ({p.id})</option>)}
          </select>
        </label>
        <label className="grow">
          What is it for?
          <input required minLength={2} maxLength={200} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
        </label>
        <label>
          Amount (₹)
          <input required type="number" min="1" max="100000" step="0.01" value={form.amount_inr}
            onChange={(e) => setForm({ ...form, amount_inr: e.target.value })} />
        </label>
        <button className="primary-button" disabled={busy}><Plus size={16} /> Make invoice</button>
      </form>

      <section className="data-card">
        <h2><ReceiptText size={17} /> Invoices <span>{data?.invoices.length}</span></h2>
        <div className="modern-table-wrapper">
          <table className="modern-table">
            <thead><tr><th>NO.</th><th>PATIENT</th><th>FOR</th><th>AMOUNT</th><th>STATUS</th><th /></tr></thead>
            <tbody>
              {data?.invoices.map((i) => (
                <tr key={i.invoice_id}>
                  <td>{i.invoice_id}</td>
                  <td>{i.patient_name || i.patient_id}</td>
                  <td>{i.description}</td>
                  <td>{rupees(i.amount_inr)}</td>
                  <td>
                    <StatusBadge tone={TONE[i.status]}>{i.status === "void" ? "cancelled" : i.status}</StatusBadge>
                    {i.extra_payments > 0 && <p className="bad">Paid once too often. Refund needed.</p>}
                  </td>
                  <td>
                    {i.status === "unpaid" && (
                      <div className="invoice-actions">
                        <button className="secondary-button compact-button" disabled={busy}
                          onClick={() => run(() => post(`/billing/invoices/${i.invoice_id}/void`))}><Ban size={14} /> Cancel</button>
                        <button className="primary-button compact-button" disabled={busy || !canPay} onClick={() => pay(i)}>
                          <CreditCard size={14} /> Pay
                        </button>
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!canPay && data && <p className="muted">To take test payments, add Razorpay test keys to .env (see README) and start the backend again.</p>}
      </section>

      {simulated && (
        <div className="modal-back" role="dialog" aria-modal="true" aria-label="Simulated payment">
          <div className="modal-box">
            <span className="simulated-label"><FlaskConical size={14} /> SIMULATED: this is not Razorpay</span>
            <h2>{rupees(simulated.order.amount_paise / 100)}</h2>
            <p>Invoice {simulated.invoice.invoice_id}, {simulated.invoice.patient_name}</p>
            <p className="muted">No Razorpay test keys are set, so this stands in for the payment window. No money moves.</p>
            <div className="modal-actions">
              <button className="secondary-button" onClick={() => setSimulated(null)}>Close</button>
              <button className="secondary-button" onClick={() => simulate(false)}>Payment fails</button>
              <button className="primary-button" autoFocus onClick={() => simulate(true)}>Payment works</button>
            </div>
          </div>
        </div>
      )}
    </AppShell>
  );
}

export default Billing;

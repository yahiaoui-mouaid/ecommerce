// Alpine components are registered here: the CSP build of Alpine cannot evaluate inline
// expressions, so every x-data name must be defined with Alpine.data() and templates may
// only reference properties, getters and methods by name.
document.addEventListener("alpine:init", () => {
  // Listing filters: collapsible on phones, always open from the lg breakpoint.
  Alpine.data("filtersPanel", () => ({
    open: false,
    toggle() {
      this.open = !this.open;
    },
    get expanded() {
      return this.open ? "true" : "false";
    },
    get panelClass() {
      return this.open ? "block" : "hidden lg:block";
    },
  }));

  // Django formsets: "add a row" clones the <template data-empty-form> with the next index.
  Alpine.data("formset", () => ({
    add() {
      const template = this.$root.querySelector("template[data-empty-form]");
      const total = this.$root.querySelector('input[name$="-TOTAL_FORMS"]');
      const index = parseInt(total.value, 10);
      this.$refs.rows.insertAdjacentHTML(
        "beforeend",
        template.innerHTML.replaceAll("__prefix__", String(index)),
      );
      total.value = String(index + 1);
    },
  }));

  // Courier settlement: live totals of the ticked parcels.
  Alpine.data("settlementCalc", () => ({
    gross: "—",
    fees: "—",
    net: "—",
    init() {
      this.recalc();
    },
    recalc() {
      const num = (input) => parseFloat((input?.value || "0").replace(/\s/g, "").replace(",", ".")) || 0;
      const fmt = (n) => `${Math.round(n).toLocaleString("fr-FR")} DA`;
      let gross = 0;
      let fees = 0;
      this.$root.querySelectorAll("tr[data-row]").forEach((row) => {
        if (!row.querySelector("[data-include]").checked) return;
        gross += num(row.querySelector("[data-amount]"));
        fees += num(row.querySelector("[data-fee]")) + num(row.querySelector("[data-return]"));
      });
      this.gross = fmt(gross);
      this.fees = fmt(fees);
      this.net = fmt(gross - fees);
    },
  }));

  Alpine.data("printPage", () => ({
    print() {
      window.print();
    },
  }));

  // Product page: price and stock follow the selected variant. Data comes from the
  // server-rendered <script id="variant-data" type="application/json">.
  Alpine.data("variantPicker", () => ({
    variants: [],
    selected: "",
    init() {
      const el = document.getElementById("variant-data");
      this.variants = el ? JSON.parse(el.textContent) : [];
      const checked = this.$root.querySelector('input[name="variant"]:checked');
      const firstInStock = this.variants.find((v) => v.stock !== "out");
      this.selected = checked ? checked.value : (firstInStock || this.variants[0] || {}).id || "";
    },
    get current() {
      return this.variants.find((v) => v.id === this.selected) || {};
    },
    get price() {
      return this.current.price || "";
    },
    get regular() {
      return this.current.regular || "";
    },
    get saving() {
      return this.current.saving || "";
    },
    get soldOut() {
      return this.current.stock === "out";
    },
    get stockText() {
      return this.current.stock_text || "";
    },
    get stockClass() {
      return { in: "text-brand", low: "text-warn", out: "text-muted" }[this.current.stock] || "";
    },
  }));
});

// Anonymous, first-party visit measurement (see apps/analytics/tracking.py). Not on the
// dashboard. Sends the page, the referring site and campaign tags; never personal data.
(function sendVisit() {
  if (location.pathname.startsWith("/gestion/") || !navigator.sendBeacon) return;
  const params = new URLSearchParams(location.search);
  const product = document.querySelector('meta[name="analytics-product"]');
  const payload = {
    p: location.pathname,
    r: document.referrer,
    us: params.get("utm_source") || "",
    uc: params.get("utm_campaign") || "",
    pid: product ? product.content : "",
  };
  navigator.sendBeacon("/e/", new Blob([JSON.stringify(payload)], { type: "application/json" }));
})();

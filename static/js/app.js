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

  // Delivery fees: tick every wilaya at once, and copy fees into the ticked rows.
  Alpine.data("wilayaBulk", () => ({
    init() {
      this.sync();
    },
    rows(kind) {
      return [...this.$root.querySelectorAll(`[data-bulk="${kind}"]`)];
    },
    toggleAll(event) {
      this.rows("check").forEach((box) => {
        box.checked = event.target.checked;
      });
      this.sync();
    },
    sync() {
      const boxes = this.rows("check");
      const ticked = boxes.filter((box) => box.checked).length;
      this.$refs.all.checked = ticked === boxes.length && ticked > 0;
      this.$refs.all.indeterminate = ticked > 0 && ticked < boxes.length;
    },
    applyFees() {
      const checks = this.rows("check");
      for (const kind of ["home", "stopdesk", "days"]) {
        const value = this.$refs[kind].value;
        if (value === "") continue;
        this.rows(kind).forEach((input, i) => {
          if (checks[i].checked) input.value = value;
        });
      }
    },
  }));
});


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

  // Product photos: a large "choose photos" area instead of the browser's plain file input.
  Alpine.data("photoPicker", () => ({
    empty: true,
    pick(event) {
      const count = event.target.files.length;
      this.empty = count === 0;
      if (count) this.$refs.status.textContent = `${count} ${this.$refs.many.content.textContent}`;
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

  // Delivery slip: the print button.
  Alpine.data("printPage", () => ({
    print() {
      window.print();
    },
  }));

  // Product page photos: arrows, thumbnails and swipe all move the same scroll-snap track.
  Alpine.data("gallery", () => ({
    index: 0,
    get position() {
      return this.index + 1;
    },
    slides() {
      return this.$refs.track ? [...this.$refs.track.children] : [];
    },
    go(i) {
      const slides = this.slides();
      if (!slides.length) return;
      this.index = (i + slides.length) % slides.length;
      // Slides are full width. In RTL pages scrollLeft runs from 0 towards negative values.
      const track = this.$refs.track;
      const sign = getComputedStyle(track).direction === "rtl" ? -1 : 1;
      track.scrollTo({ left: sign * this.index * track.clientWidth, behavior: "smooth" });
      this.mark();
    },
    prev() {
      this.go(this.index - 1);
    },
    next() {
      this.go(this.index + 1);
    },
    show(event) {
      this.go(parseInt(event.currentTarget.dataset.index, 10));
    },
    onScroll() {
      const track = this.$refs.track;
      this.index = Math.round(Math.abs(track.scrollLeft) / track.clientWidth);
      this.mark();
    },
    mark() {
      this.$root.querySelectorAll("[data-index]").forEach((thumb) => {
        thumb.toggleAttribute("data-active", Number(thumb.dataset.index) === this.index);
      });
    },
  }));

  // Quantity: − / + buttons writing into a hidden input (no free typing, capped by the cart).
  Alpine.data("qtyStepper", () => ({
    qty: 1,
    max: 1,
    init() {
      this.max = parseInt(this.$root.dataset.max, 10) || 1;
    },
    get atMin() {
      return this.qty <= 1;
    },
    get atMax() {
      return this.qty >= this.max;
    },
    dec() {
      if (this.qty > 1) this.qty -= 1;
      this.$refs.input.value = String(this.qty);
    },
    inc() {
      if (this.qty < this.max) this.qty += 1;
      this.$refs.input.value = String(this.qty);
    },
  }));

  // Product page: price and stock follow the selected variant. Data comes from the
  // server-rendered <script id="variant-data" type="application/json">.
  Alpine.data("variantPicker", () => ({
    variants: [],
    selected: "",
    showBar: false,
    init() {
      const el = document.getElementById("variant-data");
      this.variants = el ? JSON.parse(el.textContent) : [];
      const checked = this.$root.querySelector('input[name="variant"]:checked');
      const firstInStock = this.variants.find((v) => v.stock !== "out");
      this.selected = checked ? checked.value : (firstInStock || this.variants[0] || {}).id || "";
      // Phones: show the sticky purchase bar once the main button has scrolled out of view
      // (above it only, so the bar does not cover the page footer for nothing).
      if (this.$refs.buy && "IntersectionObserver" in window) {
        new IntersectionObserver(([entry]) => {
          this.showBar = !entry.isIntersecting && entry.boundingClientRect.top < 0;
        }).observe(this.$refs.buy);
      }
    },
    get barClass() {
      return this.showBar ? "translate-y-0" : "translate-y-full";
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

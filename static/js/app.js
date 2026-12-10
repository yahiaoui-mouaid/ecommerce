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

  // Post-purchase rating page: accessible 1-5 star picker backed by standard radio inputs.
  Alpine.data("starPicker", () => ({
    rating: 0,
    hovered: 0,
    init() {
      const checked = this.$root.querySelector('input[name="score"]:checked');
      this.rating = checked ? parseInt(checked.value, 10) : 0;
      this.paint();
    },
    choose(event) {
      this.rating =
        parseInt(event.currentTarget.value || event.currentTarget.dataset.star, 10) || 0;
      this.paint();
    },
    enter(event) {
      this.hovered = parseInt(event.currentTarget.dataset.star, 10) || 0;
      this.paint();
    },
    leave() {
      this.hovered = 0;
      this.paint();
    },
    paint() {
      const active = this.hovered || this.rating;
      this.$root.querySelectorAll("[data-star]").forEach((el) => {
        const n = parseInt(el.dataset.star, 10);
        el.toggleAttribute("data-filled", n <= active);
      });
    },
  }));

  // Post-purchase rating page: optional UI-only photo dropzone (no blob: img preview under strict CSP).
  const RATING_PHOTO_TYPES = new Set(["image/jpeg", "image/png", "image/webp"]);
  const RATING_PHOTO_EXT = /\.(jpe?g|png|webp)$/i;
  const RATING_PHOTO_MAX_BYTES = 8 * 1024 * 1024;

  Alpine.data("ratingPhoto", () => ({
    fileName: "",
    fileSize: "",
    errorMessage: "",
    dragDepth: 0,
    get hasFile() {
      return this.fileName !== "";
    },
    get hasError() {
      return this.errorMessage !== "";
    },
    get dragging() {
      return this.dragDepth > 0;
    },
    get dropzoneClass() {
      return this.dragging
        ? "border-brand bg-brand-soft/40"
        : "border-line-strong bg-panel/60 hover:border-brand hover:bg-brand-soft/20";
    },
    formatSize(bytes) {
      const kbUnit = this.$root.dataset.unitKb || "Ko";
      const mbUnit = this.$root.dataset.unitMb || "Mo";
      if (bytes >= 1024 * 1024) {
        return `${(bytes / (1024 * 1024)).toFixed(1)} ${mbUnit}`;
      }
      return `${Math.max(1, Math.round(bytes / 1024))} ${kbUnit}`;
    },
    acceptFile(file, syncInput) {
      this.errorMessage = "";
      if (!file) {
        this.clear();
        return;
      }
      const validType = file.type
        ? RATING_PHOTO_TYPES.has(file.type)
        : RATING_PHOTO_EXT.test(file.name || "");
      if (!validType) {
        this.resetInput();
        this.errorMessage =
          this.$root.dataset.errType ||
          "Format non pris en charge. Choisissez une image JPEG, PNG ou WebP.";
        return;
      }
      if (file.size > RATING_PHOTO_MAX_BYTES) {
        this.resetInput();
        this.errorMessage =
          this.$root.dataset.errSize ||
          "Fichier trop volumineux. La taille maximale est de 8 Mo.";
        return;
      }
      if (syncInput && typeof DataTransfer !== "undefined") {
        try {
          const dt = new DataTransfer();
          dt.items.add(file);
          this.$refs.input.files = dt.files;
        } catch {
          // Ignore browsers where DataTransfer assignment is unsupported.
        }
      }
      this.fileName = file.name;
      this.fileSize = this.formatSize(file.size);
    },
    pick(event) {
      const file = event.target.files && event.target.files[0];
      this.acceptFile(file, false);
    },
    dragEnter() {
      this.dragDepth += 1;
    },
    dragOver() {
      if (this.dragDepth === 0) this.dragDepth = 1;
    },
    dragLeave() {
      this.dragDepth = Math.max(0, this.dragDepth - 1);
    },
    drop(event) {
      this.dragDepth = 0;
      const file = event.dataTransfer && event.dataTransfer.files && event.dataTransfer.files[0];
      this.acceptFile(file, true);
    },
    resetInput() {
      if (this.$refs.input) this.$refs.input.value = "";
      this.fileName = "";
      this.fileSize = "";
    },
    clear() {
      this.resetInput();
      this.errorMessage = "";
    },
  }));

  // Checkout payment method selector (Escrow vs COD): toggles the WhatsApp OTP box cleanly.
  Alpine.data("checkoutPayment", () => ({
    method: "escrow",
    init() {
      this.method = this.$root.dataset.initial || "escrow";
    },
    get isEscrow() {
      return this.method === "escrow";
    },
    get isCod() {
      return this.method === "cod";
    },
  }));

  // Buyer dispute form toggle on confirmation and rating pages.
  Alpine.data("disputeToggle", () => ({
    open: false,
    get expanded() {
      return this.open ? "true" : "false";
    },
    toggle() {
      this.open = !this.open;
    },
    close() {
      this.open = false;
    },
  }));

  // Buyer PDF payment receipt picker on confirmation page (client-side PDF + 5 MB feedback).
  const RECEIPT_PDF_MAX_BYTES = 5 * 1024 * 1024;

  Alpine.data("receiptPdfPicker", () => ({
    fileName: "",
    fileSize: "",
    errorMessage: "",
    get hasFile() {
      return this.fileName !== "";
    },
    get hasError() {
      return this.errorMessage !== "";
    },
    formatSize(bytes) {
      const kbUnit = this.$root.dataset.unitKb || "Ko";
      const mbUnit = this.$root.dataset.unitMb || "Mo";
      if (bytes >= 1024 * 1024) {
        return `${(bytes / (1024 * 1024)).toFixed(1)} ${mbUnit}`;
      }
      return `${Math.max(1, Math.round(bytes / 1024))} ${kbUnit}`;
    },
    pick(event) {
      this.errorMessage = "";
      const file = event.target.files && event.target.files[0];
      if (!file) {
        this.clear();
        return;
      }
      const isPdf =
        (file.name || "").toLowerCase().endsWith(".pdf") &&
        (!file.type || file.type === "application/pdf");
      if (!isPdf) {
        this.resetInput();
        this.errorMessage =
          this.$root.dataset.errType || "Seuls les documents PDF (.pdf) sont acceptés.";
        return;
      }
      if (file.size > RECEIPT_PDF_MAX_BYTES) {
        this.resetInput();
        this.errorMessage =
          this.$root.dataset.errSize || "Le fichier PDF dépasse la limite autorisée de 5 Mo.";
        return;
      }
      this.fileName = file.name;
      this.fileSize = this.formatSize(file.size);
    },
    resetInput() {
      if (this.$refs.input) this.$refs.input.value = "";
      this.fileName = "";
      this.fileSize = "";
    },
    clear() {
      this.resetInput();
      this.errorMessage = "";
    },
  }));

  // Order confirmation page: copy absolute order link without inline handlers.
  Alpine.data("copyLink", () => ({
    copied: false,
    timer: null,
    get idle() {
      return !this.copied;
    },
    copy() {
      const url = this.$root.dataset.url || window.location.href;
      const done = () => {
        this.copied = true;
        clearTimeout(this.timer);
        this.timer = setTimeout(() => {
          this.copied = false;
        }, 2500);
      };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(url).then(done, () => this.fallback(url, done));
      } else {
        this.fallback(url, done);
      }
    },
    fallback(text, done) {
      const area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      try {
        document.execCommand("copy");
        done();
      } finally {
        document.body.removeChild(area);
      }
    },
  }));

  // Guest order recall ("Mes commandes") stored in localStorage with zero buyer PII.
  const SAVED_ORDERS_KEY = "boutique_saved_orders_v1";
  const SAVED_ORDERS_MAX = 10;
  const SAVED_ORDERS_MAX_AGE_MS = 60 * 24 * 60 * 60 * 1000;

  function readSavedOrders() {
    try {
      const raw = window.localStorage.getItem(SAVED_ORDERS_KEY);
      if (!raw) return [];
      const parsed = JSON.parse(raw);
      if (!Array.isArray(parsed)) return [];
      const cutoff = Date.now() - SAVED_ORDERS_MAX_AGE_MS;
      const cleaned = parsed.filter(
        (item) =>
          item &&
          typeof item.ref === "string" &&
          typeof item.url === "string" &&
          item.url.startsWith("/") &&
          !item.url.startsWith("//") &&
          typeof item.savedAt === "number" &&
          item.savedAt >= cutoff,
      );
      if (cleaned.length !== parsed.length) {
        writeSavedOrders(cleaned);
      }
      return cleaned.slice(0, SAVED_ORDERS_MAX);
    } catch {
      return [];
    }
  }

  function writeSavedOrders(list) {
    try {
      window.localStorage.setItem(SAVED_ORDERS_KEY, JSON.stringify(list.slice(0, SAVED_ORDERS_MAX)));
    } catch {
      // Ignore storage errors (private mode / quota).
    }
  }

  function saveOrderFromDom() {
    const marker = document.querySelector("[data-save-order]");
    if (!marker) return;
    const ref = (marker.dataset.orderRef || "").trim();
    const url = (marker.dataset.orderUrl || "").trim();
    const sellerCode = (marker.dataset.sellerCode || "").trim();
    if (!ref || !url.startsWith("/") || url.startsWith("//")) return;
    const existing = readSavedOrders().filter((item) => item.ref !== ref);
    existing.unshift({ ref, url, sellerCode, savedAt: Date.now() });
    writeSavedOrders(existing);
  }

  Alpine.data("savedOrders", () => ({
    orders: [],
    open: false,
    init() {
      saveOrderFromDom();
      this.orders = readSavedOrders();
      this.renderList();
    },
    get hasOrders() {
      return this.orders.length > 0;
    },
    get count() {
      return this.orders.length;
    },
    get expanded() {
      return this.open ? "true" : "false";
    },
    toggle() {
      this.open = !this.open;
    },
    close() {
      this.open = false;
    },
    renderList() {
      const listEl = this.$refs.list;
      if (!listEl) return;
      listEl.textContent = "";
      const prefix = this.$root.dataset.sellerPrefix || "ID: ";
      this.orders.forEach((item) => {
        const li = document.createElement("li");
        const link = document.createElement("a");
        link.href = item.url;
        link.className =
          "flex items-center justify-between gap-2 rounded-lg px-3 py-2 text-sm text-ink no-underline hover:bg-panel";
        const refSpan = document.createElement("span");
        refSpan.className = "font-bold tracking-wider";
        refSpan.dir = "ltr";
        refSpan.textContent = item.ref;
        link.appendChild(refSpan);
        if (item.sellerCode) {
          const sellerSpan = document.createElement("span");
          sellerSpan.className = "font-mono text-xs text-muted";
          sellerSpan.dir = "ltr";
          sellerSpan.textContent = `${prefix}${item.sellerCode}`;
          link.appendChild(sellerSpan);
        }
        li.appendChild(link);
        listEl.appendChild(li);
      });
    },
  }));
});

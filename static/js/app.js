// Alpine components are registered here: the CSP build of Alpine cannot evaluate inline
// expressions, so every x-data name must be defined with Alpine.data().
document.addEventListener("alpine:init", () => {});

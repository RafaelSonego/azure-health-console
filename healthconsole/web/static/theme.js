// Loaded in <head>, before the stylesheet paints, so a picked theme shows at once instead of the system one first.
(function () { try { var t = localStorage.getItem("ahc.theme"); if (t === "light" || t === "dark") document.documentElement.setAttribute("data-theme", t); } catch (e) {} })();

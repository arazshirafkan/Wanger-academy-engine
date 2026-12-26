/*
 * Persian wording for fixed labels in the older screens, and names for inputs
 * that only have a placeholder. Text written by people is never changed: only
 * labels, buttons, headings of forms, and options with a fixed code are read.
 */
"use strict";
(() => {
  const FA = {
    "None": "بدون", "Static": "ثابت", "Zoom in": "نزدیک‌شدن", "Zoom out": "دورشدن", "Slow zoom": "نزدیک‌شدن آرام",
    "Pan left": "حرکت به چپ", "Pan right": "حرکت به راست", "Pan up": "حرکت به بالا", "Pan down": "حرکت به پایین",
    "Cut": "برش ساده", "Fade": "محوشدن", "Wipe left": "جاروب به چپ", "Slide right": "لغزش به راست", "Smooth left": "لغزش نرم به چپ", "Circle open": "بازشدن دایره‌ای", "Pixelize": "پیکسلی",
    "Grayscale": "سیاه‌وسفید", "Sepia": "قهوه‌ای قدیمی", "Contrast": "کنتراست بیشتر", "Vignette": "گوشه‌های تیره",
    "Transition": "گذار", "Transition ms": "مدت گذار (میلی‌ثانیه)", "Effect": "جلوه", "Camera": "دوربین", "Default camera": "دوربین پیش‌فرض", "Default transition": "گذار پیش‌فرض", "Default effect": "جلوهٔ پیش‌فرض",
    "Background music": "موسیقی زمینه", "Storyboard": "استوری‌بورد", "Narration": "گویندگی", "Approved audio": "صدای تأییدشده",
    "Start (ms)": "شروع (میلی‌ثانیه)", "End (ms)": "پایان (میلی‌ثانیه)", "Export SRT": "خروجی SRT", "Export WebVTT": "خروجی WebVTT",
    "Full HD 1080p": "فول‌اچ‌دی ۱۰۸۰", "4K UHD": "4K", "Vertical 9:16": "عمودی ۹:۱۶", "Square 1:1": "مربع ۱:۱", "FPS": "فریم در ثانیه", "Output path": "نام فایل خروجی",
    "Submit for review": "فرستادن برای بازبینی", "Approve after review": "تأیید پس از بازبینی",
    "Editor": "ویرایشگر", "Reviewer": "بازبین", "Viewer": "بیننده", "Admin": "مدیر",
    "Pending": "در انتظار", "In progress": "در حال انجام", "Complete": "کامل", "Blocked": "متوقف",
    "Category": "دسته", "Architecture": "معماری", "Civil": "عمران", "Education": "آموزشی", "General": "عمومی",
    "Technical diagram": "نمودار فنی", "Infographic": "اینفوگرافیک", "Technical": "فنی", "Minimal": "ساده", "Documentary": "مستند", "Architectural": "معماری", "English": "انگلیسی",
    "image": "تصویر", "diagram": "نمودار", "video": "ویدیو", "animation": "پویانمایی", "audio": "صدا",
    "Attribution": "متن ذکر منبع", "Connections as 0-1, 1-2": "اتصال‌ها، مثل 0-1, 1-2", "Context and visual brief": "توضیح موضوع و تصویر", "Creator": "سازنده", "Creator / model": "سازنده / مدل",
    "Diagram nodes, one per line": "اجزای نمودار، هر خط یکی", "Infographic facts as Label | Value, one per line": "داده‌ها به شکل عنوان | مقدار، هر خط یکی",
    "License URL": "نشانی مجوز", "License name": "نام مجوز", "Model / source URL": "نشانی مدل یا منبع", "Model / workflow": "مدل / روش کار", "Model license": "مجوز مدل", "Rights holder": "صاحب حقوق", "Rights review notes": "یادداشت بررسی حقوق", "Subject": "موضوع",
  };
  const NAMED = "input:not([type=hidden]):not([type=submit]),textarea,select";
  const word = text => FA[text.trim()];
  function polish(root) {
    if (root.nodeType !== 1) return;
    const all = selector => [...(root.matches(selector) ? [root] : []), ...root.querySelectorAll(selector)];
    if (lang === "fa") {
      for (const node of all("option,label,button,summary")) {
        if (node.tagName === "OPTION" && !/^[a-z0-9_:.-]{0,24}$/i.test(node.value) && !word(node.value)) continue;
        for (const child of node.childNodes) if (child.nodeType === 3 && word(child.data)) child.data = word(child.data);
      }
      for (const node of all("[placeholder]")) if (word(node.placeholder)) node.placeholder = word(node.placeholder);
    }
    for (const node of all(NAMED)) if (node.placeholder && !node.labels?.length && !node.hasAttribute("aria-label")) node.setAttribute("aria-label", node.placeholder);
  }
  new MutationObserver(changes => changes.forEach(change => change.addedNodes.forEach(polish))).observe(document.querySelector("#content"), { childList: true, subtree: true });
})();

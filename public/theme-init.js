try {
  var choice = localStorage.getItem("forteachers.theme");
  if (choice === "light" || choice === "dark") document.documentElement.dataset.theme = choice;
} catch (_) {}

"use strict";

const button = document.querySelector("#replay");
const stages = [...document.querySelectorAll("#stages li")];
let timers = [];
button.addEventListener("click", () => {
  timers.forEach(clearTimeout);
  timers = [];
  stages.forEach(stage => stage.classList.add("pending"));
  stages.forEach((stage, index) => {
    const delay = matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : (index + 1) * 240;
    timers.push(setTimeout(() => stage.classList.remove("pending"), delay));
  });
});
button.click();

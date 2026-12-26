const display = document.querySelector("output");
let left = 0, op = "", reset = true;
const operations = {
    "+": (a,b) => a+b, "-": (a,b) => a-b,
    "*": (a,b) => a*b, "/": (a,b) => a/b
};
function press(key) {
    if (key === "C") {
        display.value = "0";
        op = "";
        reset = true;
    } else if (/^[0-9.]$/.test(key)) {
        let value = reset ? "0" : display.value;
        if (key === "." && value.includes(".")) return;
        display.value = value === "0" && key !== "." ? key : value + key;
        reset = false;
    } else {
        if (display.value === "Error") return;
        const right = Number(display.value);
        left = op && !reset ? operations[op](left,right) : right;
        display.value = Number.isFinite(left) ? String(+left.toPrecision(12)) : "Error";
        op = key === "=" ? "" : key;
        reset = true;
    }
}
for (const key of "789/456*123-C0.+=") {
    const button = document.createElement("button");
    button.textContent = key;
    if (key === "=") button.style.gridColumn = "span 4";
    button.onclick = () => press(key);
    document.querySelector("section").append(button);
}

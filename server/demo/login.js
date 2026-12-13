const eye = document.querySelector(".eye");
eye.addEventListener("click", () => {
  const input = document.getElementById("password");
  const show = input.type === "password";
  input.type = show ? "text" : "password";
  eye.setAttribute("aria-pressed", String(show));
});

async function signIn() {
  const email = document.getElementById("email").value.trim();
  const password = document.getElementById("password").value;
  const error = document.getElementById("error");
  if (!email || !password) {
    error.textContent = "Enter your email and password.";
    console.warn("sign-in blocked: missing fields");
    return;
  }
  console.info("sign-in submitted");
  const response = await fetch("/demo/api/login", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  if (!response.ok) {
    error.textContent = "Wrong email or password.";
    return;
  }
  location.href = "welcome?email=" + encodeURIComponent(email);
}

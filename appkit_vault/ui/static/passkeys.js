// Runs the WebAuthn dialogs of the browser for the sign-in and Passkeys pages.
(() => {
  const EXPLAIN = {
    NotAllowedError:
      "No passkey was used. If the browser warns about the certificate, run “appkit-vault trust” first.",
    InvalidStateError: "This device already has a passkey for the vault.",
  };

  const post = async (url, body) => {
    const headers = JSON.parse(document.body.getAttribute("hx-headers") || "{}");
    headers["Content-Type"] = "application/json";
    const response = await fetch(url, { method: "POST", headers, body: JSON.stringify(body) });
    const data = response.redirected ? {} : await response.json().catch(() => ({}));
    if (!response.ok || response.redirected) {
      throw new Error(data.error || "The page has expired; reload it.");
    }
    return data;
  };

  const signIn = async () => {
    const options = await post("/ui/login/passkey/options", {});
    const publicKey = PublicKeyCredential.parseRequestOptionsFromJSON(options);
    const credential = await navigator.credentials.get({ publicKey });
    return post("/ui/login/passkey", credential.toJSON());
  };

  const add = async (form) => {
    const options = await post("/ui/passkeys/options", {});
    const publicKey = PublicKeyCredential.parseCreationOptionsFromJSON(options);
    const credential = await navigator.credentials.create({ publicKey });
    return post("/ui/passkeys", { name: form.elements.name.value, credential: credential.toJSON() });
  };

  const run = async (form, action) => {
    const button = form.querySelector("button");
    const error = form.querySelector("[data-passkey-error]");
    error.hidden = true;
    button.disabled = true;
    try {
      if (!window.PublicKeyCredential?.parseCreationOptionsFromJSON) {
        throw new Error("This browser is too old for passkeys.");
      }
      const { location } = await action(form);
      window.location.assign(location);
    } catch (exc) {
      error.textContent = EXPLAIN[exc.name] || exc.message;
      error.hidden = false;
      button.disabled = false;
    }
  };

  document.addEventListener("submit", (event) => {
    const form = event.target;
    const action = form.matches("[data-passkey-login]")
      ? signIn
      : form.matches("[data-passkey-add]") && add;
    if (!action) return;
    event.preventDefault();
    run(form, action);
  });
})();

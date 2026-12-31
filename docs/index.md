---
type: home
profiles: []
sources: []
layout: home
hero:
  name: appkit-vault
  text: The local secret store
  tagline: A development secret store for macOS, Windows and Linux that speaks the Azure Key Vault secrets API.
  actions:
    - theme: brand
      text: Get started
      link: /user/
    - theme: alt
      text: Developer guide
      link: /developer/
features:
  - icon: "lucide:key-round"
    title: Azure Key Vault API
    details: The official Azure SDKs and plain REST calls work. Only the client setup changes.
    link: /user/azure-key-vault
    linkText: Connect a client
  - icon: "lucide:lock"
    title: Encrypted on disk
    details: AES-256-GCM encrypts every value. The vault generates the passphrase and never shows it.
    link: /user/settings#encryption
    linkText: See how encryption works
  - icon: "lucide:user-check"
    title: Sign in with GitHub
    details: No passwords. You sign in with the GitHub device flow or a passkey, and an allow list decides who may.
    link: /user/settings#who-may-sign-in
    linkText: Choose who may sign in
  - icon: "lucide:container"
    title: Local only
    details: It listens on 127.0.0.1 only. Containers on the same machine can still reach it.
    link: /user/containers
    linkText: Connect a container
---

> [!WARNING]
> **The vault is for development only.** Do not use it in production.

<div class="home-row">
<div>

## How it works

Applications read secrets from the vault the same way they read them from a real Azure Key Vault.

- Point an Azure SDK or plain REST calls at `https://localhost:8443`.
- GitHub confirms who you are when you sign in.
- The secrets stay on your machine, encrypted on disk.

[Connect your application](user/azure-key-vault.md)

</div>

![Applications and browsers reach the vault on localhost, the vault asks GitHub who you are, and the secrets are encrypted on disk](diagrams/overview.svg)

</div>

<div class="home-row">
<div>

## Manage your secrets

You manage the secrets in the web interface or on the command line.

[Use the vault](user/use.md)

</div>

![The Secrets page of the web interface](user/images/secret-list.png)

</div>

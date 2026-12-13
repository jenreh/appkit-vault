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
    details: The official Azure Key Vault SDKs and plain REST calls work against it. Only the URL changes.
    link: /user/azure-key-vault
    linkText: Use it as a local Azure Key Vault
  - icon: "lucide:lock"
    title: Encrypted on disk
    details: Every value is encrypted with AES-256-GCM. The vault generates the passphrase and never shows it.
    link: /user/security
    linkText: Security
  - icon: "lucide:user-check"
    title: Sign in with GitHub
    details: No passwords. You sign in with the GitHub device flow, and an allow list decides who may.
    link: /user/settings
    linkText: Settings and access
  - icon: "lucide:container"
    title: Local only
    details: It listens on 127.0.0.1 only. Containers on the same machine can still reach it.
    link: /user/containers
    linkText: Containers
---

# appkit-vault

A secret store for development, not for production. Applications read it through `appkit-commons` with `SECRET_PROVIDER=appkit_vault` or `SECRET_PROVIDER=azure`, using the same client as a real Azure Key Vault.

![The Secrets page of the web interface](user/images/secrets.png)

- [User guide](user/index.md): install, start and use the vault.
- [Developer guide](developer/index.md): how the code works and how to test a change.

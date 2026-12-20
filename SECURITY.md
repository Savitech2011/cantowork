# Security

CantoWork can control your computer and holds your API keys, so we take security reports seriously.

## Reporting a vulnerability

Please **don't open a public issue**. Use GitHub's private "Report a vulnerability" button on this
repository (Security tab), or the contact form at <https://cantowork.vercel.app/contact.html>.
We'll reply within a few days.

## How secrets are kept

- Your API keys and Wallet secrets are encrypted on your PC (Windows DPAPI, or a Keychain-held key on macOS).
- The agent uses a Wallet secret by name. It never sees the value, and values are masked in chats and logs.
- If you turn on the cloud runner, the keys you give it are encrypted in the CantoWork cloud and used only
  for your cloud automations. You can remove them at any time in Settings → Set up.

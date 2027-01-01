# Contacts for the panel's phone

The Phone app of a P4NOS panel can show the contacts you keep in Home Assistant. You manage them there once, and every panel gets the same list.

This integration does not manage contacts itself. [VoIP Stack](https://github.com/n-IA-hane/esphome-intercom) (MIT, installed through HACS) does it
well: it has a **Contacts** page in the sidebar and imports existing address books. A small automation sends the list to the panel.

You do not need its phone functions. The panel stays registered at your router or SIP provider as before.

## 1. Bring your contacts into VoIP Stack

Install VoIP Stack as its own page describes. Then choose what fits:

| Your contacts are in | Way |
|---|---|
| Nextcloud, iCloud, Radicale, Baïkal or another CardDAV server | **Add address book**: synchronised, one way |
| Google Contacts, Outlook | export there as CSV or vCard, then **Contacts → Import** |
| a phone or another program | export as vCard (.vcf), then **Contacts → Import** |
| a FRITZ!Box | no direct import. If its phone book comes from an online address book, use that one. Else enter the contacts by hand |
| nowhere yet | **Contacts → Add contact** |

An address book is set to **Caller ID only** at first. Set **Share with phones** to **All** or to **Categories**, or switch off "Only shared contacts"
in the next step.

## 2. Send them to the panel

1. Settings → Automations & scenes → **Blueprints** → **Import blueprint**, with this address:
   `https://github.com/p1ngb4ck/esphome-media-relay/blob/main/blueprints/automation/esphome_media_relay/phone_contacts.yaml`
2. Create an automation from **P4NOS: phone contacts from VoIP Stack** and enter the panel's name as in its network address, for example `p4-panel`
   for `p4-panel.local`. One automation per panel.
3. Run the automation once from its menu. From then on it runs when the shared contacts change and once a day.

## Good to know

- A panel keeps **24 contacts**. With more, the first 24 by name are sent. Use categories in VoIP Stack to choose.
- The list replaces the contacts on the panel. An empty list is not sent, so the panel then keeps the ones it has.
- Each contact has one number on the panel: the preferred one, else the mobile number, else the first. Without a number its SIP address is used.
- The name of a caller comes from your router or provider. The panel does not look it up in this list yet, and it shows no pictures yet.

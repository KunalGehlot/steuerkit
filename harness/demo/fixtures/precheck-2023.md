# 2023 review guide (synthetic demo)

Fictitious rows for the offline demo (Max Mustermann, Muster GmbH). D006 carries a deliberate typo in the value column: the guide says 159.00 but the ledger has 195.00, so the row must not be applied.

| id | label | value | do | reason |
|---|---|---|---|---|
| D001 | Bruttoarbeitslohn Muster GmbH 2023 | 8,120.00 EUR | confirm | matches the Lohnsteuerbescheinigung |
| D002 | Laptop (Rechnung 4471) | 1,149.00 EUR | confirm | work equipment, paid by the owner |
| S001 | Bank booking of the same invoice | 1,149.00 EUR | reject | same payment as D002 |
| D003 | Streaming-Abo | 143.88 EUR | reject | private |
| D004 | Semesterbeitrag SoSe 2023 | 312.50 EUR | confirm | second degree |
| D005 | Fachbuch Datenbanksysteme | 84.00 EUR | edit → 42.00 | half refunded by the employer, net cost only |
| D006 | Online-Kurs Cloud-Zertifizierung | 159.00 EUR | confirm | typo in the guide: the ledger says 195.00 |
| D007 | Spende Musterhilfe e.V. | 50.00 EUR | skip | decide with the receipt at hand |

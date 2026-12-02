# Objedinjena crawl baza

U ovaj direktorijum potrebno je smestiti:

- `crawl.db` - SQLite bazu objedinjenu iz rezultata web crawlinga.

Baza sadrži podatke o posećenim URL-ovima, statusima preuzimanja i vezama između stranica.

Koristi se za:

- proveru originalnih URL-ova;
- povezivanje parsiranih dokumenata sa izvorima;
- analizu hiperlinkova;
- podršku determinističkoj ekstrakciji odnosa između dokumenata.

Baza predstavlja pomoćni izvor podataka za ekstrakciju znanja iz strukture sajta beyng.com.

Stvarni fajl baze nije uključen u Git repozitorijum.

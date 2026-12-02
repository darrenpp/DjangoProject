# Import Intelligence Preview

`preview_import_intelligence` is a read-only assessment command for unfamiliar CSV and Excel layouts. It does not call an importer, create database rows, modify source files, or retain raw row values in its report.

```powershell
.\.venv\Scripts\python.exe manage.py preview_import_intelligence `
  --file C:\safe\incoming\workbook.xlsx `
  --output C:\safe\review\workbook-preview.json `
  --proposed-profile-output C:\safe\review\workbook-proposed-mappings.json
```

It proposes scope, target model, explicit field aliases, unmapped headers and aggregate coverage. Every result remains subject to authorised review; ambiguous scope, generic headings, automatic promotion, merging and overwriting are deliberately excluded.

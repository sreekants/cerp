# webos fixture

A small, unmodified sample of the webos application tree (`portal/`, copied from
`G:\cluster\wwwroot\portal`) and the Cortex datasource map (`datasources.xml`, from
`cortex/web/config/Inetpub/sys/config/`), used by the registry and exposure tests. The models were chosen
to cover each registry case: soft and hard delete, a Script model with WSIDL, an explicit `<Table>`, an
unmapped datasource, a derived table that does not exist, and a datasource with no template database.

Tests copy `data/template/*.s3db` to a temporary folder before opening them; nothing here is a database.

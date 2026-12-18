disable_mlock = true
ui = true
api_addr = "http://127.0.0.1:8200"
listener "tcp" {
  address = "127.0.0.1:8200"
  tls_disable = true
}
storage "file" {
  path = ".state/bao"
}
seal "azurekeyvault" {
  auth_method = "managed_identity"
  client_id = "local-openbao"
  vault_name = "127"
  resource = "0.0.1:8443"
  key_name = "openbao"
}

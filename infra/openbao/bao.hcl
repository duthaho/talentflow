storage "file" {
  path = "/openbao/file"
}
listener "tcp" {
  address = "0.0.0.0:8200"
  tls_disable = true
}
disable_mlock = true
ui = false
audit "file" "file" {
  options {
    file_path = "/openbao/logs/audit.log"
  }
}

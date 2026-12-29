variable "organization" {
  description = "Snowflake organization name (scripts/tf.sh reads it from the personal config)"
  type        = string
}

variable "account" {
  description = "Snowflake account name"
  type        = string
}

variable "user" {
  description = "Login used to run Terraform (key-pair authentication)"
  type        = string
}

variable "private_key_path" {
  description = "Path to the private key of that user; the key never enters the repository"
  type        = string
  sensitive   = true
}

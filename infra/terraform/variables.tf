variable "project" {
  description = "GCP project to deploy into."
  type        = string
}

variable "region" {
  type    = string
  default = "us-central1"
}

variable "zone" {
  type    = string
  default = "us-central1-a"
}

variable "name" {
  description = "Prefix for every resource, so several copies can share a project."
  type        = string
  default     = "robin"
}

variable "machine_type" {
  description = "Chromium needs memory: 2 vCPU / 8 GB is the smallest comfortable size."
  type        = string
  default     = "e2-standard-2"
}

variable "data_disk_gb" {
  description = "Persistent disk for runs, screenshots, files and the secrets store (BTA_DATA_DIR)."
  type        = number
  default     = 20
}

variable "source_archive" {
  description = "The app's code as a tar.gz, made by infra/package.sh."
  type        = string
  default     = "../build/robin.tar.gz"
}

variable "model_provider" {
  description = "models.provider on the VM: vertex-gemini (the VM's service account, in this project) or gemini-api."
  type        = string
  default     = "vertex-gemini"
  validation {
    condition     = contains(["vertex-gemini", "gemini-api"], var.model_provider)
    error_message = "model_provider is vertex-gemini or gemini-api."
  }
}

variable "gemini_api_key_secret" {
  description = "gemini-api only: the Secret Manager secret (in this project) holding the key. Create it yourself so the key never enters Terraform state."
  type        = string
  default     = ""
}

variable "ssh_members" {
  description = "Who may open the IAP tunnel, e.g. [\"user:someone@example.com\"]."
  type        = list(string)
  default     = []
}

terraform {
  required_version = "= 1.12.2"
  backend "local" {
    path = "/state/stage.tfstate"
  }
  required_providers {
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "2.37.1"
    }
  }
}

provider "kubernetes" {
  config_path = "/auth/local.kubeconfig"
  host        = "https://cluster:6443"
}

variable "hosts" {
  type = map(string)
}
variable "release" {
  type = string
  validation {
    condition     = can(regex("^[a-f0-9]{24}$", var.release))
    error_message = "Use the image pair fingerprint."
  }
}

resource "kubernetes_deployment_v1" "stage" {
  metadata {
    name      = "aether"
    namespace = "aether-stage"
  }
  spec {
    replicas               = 1
    revision_history_limit = 3
    selector {
      match_labels = { app = "aether" }
    }
    template {
      metadata {
        labels = { app = "aether" }
      }
      spec {
        automount_service_account_token = false
        dns_policy                      = "Default"
        dynamic "host_aliases" {
          for_each = merge(var.hosts, { api = "127.0.0.1" })
          content {
            ip        = host_aliases.value
            hostnames = [host_aliases.key]
          }
        }
        dynamic "container" {
          for_each = { api = 8000, web = 4200 }
          content {
            name              = container.key
            image             = format("docker.io/library/aether-%s:%s", container.key, var.release)
            image_pull_policy = "Never"
            port {
              container_port = container.value
            }
            dynamic "env_from" {
              for_each = container.key == "api" ? [1] : []
              content {
                secret_ref {
                  name = "api-env"
                }
              }
            }
            readiness_probe {
              http_get {
                path = "/api/v1/health/ready"
                port = container.value
              }
              period_seconds = 5
            }
            liveness_probe {
              http_get {
                path = "/api/v1/health/live"
                port = container.value
              }
              initial_delay_seconds = 20
            }
            security_context {
              allow_privilege_escalation = false
              capabilities {
                drop = ["ALL"]
              }
            }
            resources {
              requests = { cpu = "50m", memory = "64Mi" }
              limits   = { cpu = "1", memory = "384Mi" }
            }
          }
        }
      }
    }
  }
  timeouts {
    create = "3m"
    update = "3m"
  }
}

resource "kubernetes_service_v1" "stage" {
  metadata {
    name      = "aether"
    namespace = kubernetes_deployment_v1.stage.metadata[0].namespace
  }
  spec {
    selector = { app = "aether" }
    port {
      port        = 80
      target_port = 4200
      node_port   = 30420
    }
    type = "NodePort"
  }
}

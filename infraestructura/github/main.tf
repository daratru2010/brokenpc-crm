# El repositorio del CRM como código: quién puede cambiar main y con qué condiciones.
# Se aplica con OpenTofu. Ver README.md.
terraform {
  required_version = ">= 1.10"
  required_providers {
    github = {
      source  = "integrations/github"
      version = "6.13.0"
    }
  }
}

variable "propietario" {
  type    = string
  default = "daratru2010"
}

variable "repositorio" {
  type    = string
  default = "brokenpc-crm"
}

variable "clave_claude" {
  description = "Token de `claude setup-token`, ya cifrado con la clave pública del repositorio. Vacío: no se gestiona."
  type        = object({ valor = string, id_clave = string })
  default     = null
}

provider "github" {
  owner = var.propietario # el token llega por la variable de entorno GITHUB_TOKEN
}

# Ya existe: se incorpora al estado en vez de crearse
import {
  to = github_repository.crm
  id = var.repositorio
}

resource "github_repository" "crm" {
  name        = var.repositorio
  description = "Mini-CRM de una empresa ficticia, con agentes de IA controlados. Práctica de ASIR."
  visibility  = "public"
  topics      = ["asir", "claude", "flask", "postgresql", "row-level-security"]

  has_issues   = true
  has_wiki     = false
  has_projects = false

  allow_merge_commit     = true
  allow_squash_merge     = false
  allow_rebase_merge     = false
  delete_branch_on_merge = true

  lifecycle {
    prevent_destroy = true # ningún apply puede borrar el repositorio
    ignore_changes  = [homepage_url]
  }
}

resource "github_repository_ruleset" "main" {
  name        = "main-protegida"
  repository  = github_repository.crm.name
  target      = "branch"
  enforcement = "active"

  conditions {
    ref_name {
      include = ["~DEFAULT_BRANCH"]
      exclude = []
    }
  }

  # Sin excepciones: tampoco el dueño puede saltársela
  rules {
    deletion         = true
    non_fast_forward = true

    pull_request {
      required_approving_review_count = 0 # trabaja una sola persona, y nadie puede aprobar su propia PR
    }

    required_status_checks {
      dynamic "required_check" {
        for_each = ["calidad", "escaneo", "imagen"]
        content {
          context        = required_check.value
          integration_id = 15368 # GitHub Actions: otra aplicación no puede dar la prueba por buena
        }
      }
    }
  }
}

resource "github_actions_secret" "claude" {
  count           = var.clave_claude == null ? 0 : 1
  repository      = github_repository.crm.name
  secret_name     = "CLAUDE_CODE_OAUTH_TOKEN"
  key_id          = var.clave_claude.id_clave
  value_encrypted = var.clave_claude.valor
}

output "regla" {
  value = "main-protegida (${github_repository_ruleset.main.ruleset_id})"
}

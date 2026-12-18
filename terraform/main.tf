provider "aws" {
  region = "us-east-1"
}

variable "vpc_id" {
  type    = string
  default = "vpc-00000000"
}

variable "subnet_ids" {
  type    = list(string)
  default = ["subnet-00000001", "subnet-00000002"]
}

variable "legacy_weight" {
  type    = number
  default = 100
}

variable "new_weight" {
  type    = number
  default = 0
}

resource "aws_ecr_repository" "app" {
  name                 = "legacy-billing"
  image_tag_mutability = "IMMUTABLE"
  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_lb" "app" {
  name               = "billing"
  load_balancer_type = "application"
  internal           = true
  subnets            = var.subnet_ids
}

resource "aws_lb_target_group" "legacy" {
  name        = "billing-legacy"
  port        = 8080
  protocol    = "HTTP"
  target_type = "ip"
  vpc_id      = var.vpc_id
  health_check {
    path = "/health"
  }
}

resource "aws_lb_target_group" "new" {
  name        = "billing-new"
  port        = 8080
  protocol    = "HTTP"
  target_type = "ip"
  vpc_id      = var.vpc_id
  health_check {
    path = "/health"
  }
  deregistration_delay = 60
}

resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.app.arn
  port              = 80
  protocol          = "HTTP"
  default_action {
    type = "forward"
    forward {
      target_group {
        arn    = aws_lb_target_group.legacy.arn
        weight = var.legacy_weight
      }
      target_group {
        arn    = aws_lb_target_group.new.arn
        weight = var.new_weight
      }
    }
  }
}

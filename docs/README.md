# 🏥 Unity Care Hospital Sovereign (UCH)

[![Deployment](https://img.shields.io/badge/Status-Deployment--Ready-green)]()
[![Security](https://img.shields.io/badge/Security-Hardened-blue)]()
[![Architecture](https://img.shields.io/badge/Architecture-Sovereign--First-purple)]()
[![Stack](https://img.shields.io/badge/Stack-Node.js%20%7C%20MongoDB%20%7C%20Docker-black)]()
[![License](https://img.shields.io/badge/license-TESL%20v2.0-blue)]()

---

## 🧠 What This Is

**Unity Care Hospital Sovereign (UCH)** is a **self-hosted healthcare infrastructure platform** designed for:

* 🏥 Hospital groups
* 🌍 National health systems
* 🏛️ Sovereign cloud deployments

It enables institutions to **own their infrastructure, control their data, and eliminate SaaS dependency**.

---

## ⚠️ Positioning (Honest & Critical)

This is **NOT a finished SaaS product**.

This is:

✔ A **secure backend infrastructure**
✔ A **deployable hospital system foundation**
✔ A **commercial asset for institutional pilots and acquisition**

---

## 🏗️ Architecture

```text
Client → Nginx → Node.js API → MongoDB
```

### Core Stack

* Node.js + Express API
* MongoDB 7 (authenticated)
* JWT Authentication + Refresh Tokens
* Docker Compose (multi-service deployment)
* Nginx Reverse Proxy
* Rate Limiting + CORS + Helmet security

---

## 🔐 Security Features

* Password hashing (bcrypt)
* JWT access + refresh tokens
* Token revocation (blacklist)
* MongoDB authentication
* Rate limiting (global + auth routes)
* Secure headers (Helmet + custom headers)
* Non-root Docker containers

---

## ⚙️ What You Get

* `/backend` → production API
* `/deploy` → Docker orchestration
* `/website` → landing/demo
* `/docs` → institutional materials
* `/labs` → experimental modules

---

## 🚀 Quick Deployment

```bash
docker compose up -d --build
```

Check:

```bash
curl http://localhost:5000/health
curl http://localhost/health
```

---

## 🧪 Current Capabilities

✔ Authentication system (register/login/refresh/logout)
✔ Secure API foundation
✔ Dockerized infrastructure
✔ Reverse proxy setup

---

## ⚠️ Roadmap (Not Fully Implemented Yet)

* Patient management module
* Appointment system
* Medical records
* Full audit logging
* Advanced RBAC enforcement
* Compliance certifications (HIPAA / GDPR formalization)

---

## 💼 Institutional Pricing

### 🟢 Pilot Deployment — **Price on application**

* 30–90 day validation
* Single hospital
* Technical onboarding

---

### 🟡 Institutional License — **Price on application**

* Full deployable system
* Institution-branded deployment capability
* Private deployment

---

### Perpetual on-prem licence — **from Price on application**

* Full platform deployment
* Private cloud or on-prem model
* Annual maintenance 15% of the licence

---

### Hosted version — **from Price on application per year**

* Managed hosted deployment
* Annual maintenance included

---

### Paid pilot — **Price on application for 90 days**

* One department or one hospital
* Fully credited against the licence
* Technical onboarding and support

Gulf: perpetual licence from Price on application / Price on application / Price on application

Final price depends on bed count. Ask for a quote.
## 📊 Market Position

UCH is positioned in the **infrastructure layer** of healthcare IT.

* No SaaS lock-in
* No vendor dependency
* Deployment and data ownership model

---

## ⚠️ Transparency

* UI is limited
* Clinical modules are in progress
* Compliance is architecture-ready, not certified

---

## 🎯 Who This Is For

* Hospital owners tired of SaaS
* Governments building digital health systems
* Investors acquiring infrastructure assets

---

## 📬 Contact

📧 [info@uch.teosegypt.com](mailto:info@uch.teosegypt.com)
🌐 GitHub: [https://github.com/Elmahrosa/Unity-Care-Hospital-Sovereign](https://github.com/Elmahrosa/Unity-Care-Hospital-Sovereign)

---

## 🧠 Final Statement

> UCH is not a product.
> It is a **healthcare infrastructure asset**.


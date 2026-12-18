
# 🏥 CarePoint – Smart Hospital Management System

<p align="center">
  <img src="static/images/carepoint-logo.png" alt="CarePoint Logo" width="150">
</p>

<h3 align="center">
  AI-Powered Smart Healthcare Management Platform
</h3>

<p align="center">
  A modern hospital management system designed to simplify healthcare services through intelligent technology.
</p>

---

## 📸 Project Screenshots

### 🏠 Home Page
![CarePoint Home Page](screenshots/home.png)

### 📊 Dashboard
![CarePoint Dashboard](screenshots/dashboard.png)

### 👨‍⚕️ Doctor Management
![Doctor Management](screenshots/doctors.png)

### 📅 Appointment Booking
![Appointment Booking](screenshots/appointments.png)

### 🤖 AI Health Assistant
![AI Health Assistant](screenshots/ai-assistant.png)

### 🩺 Patient Health Timeline
![Patient Health Timeline](screenshots/health-timeline.png)

### 🧬 3D Anatomy Explorer
![3D Anatomy Explorer](screenshots/anatomy.png)

---

## 📌 About The Project

**CarePoint** is an AI-powered Smart Hospital Management System developed using Python Flask and MySQL.

The platform helps patients, doctors, and administrators manage hospital activities efficiently.

It provides appointment booking, smart token management, patient health records, AI-powered health assistance, and multilingual support through a user-friendly interface.

The project aims to make healthcare management more accessible, organized, and efficient.

---

## ✨ Key Features

### 👤 User Management
- Patient Registration and Login
- Doctor Login
- Admin Dashboard
- Role-Based Access Control
- Secure Authentication

### 📅 Appointment Management
- Online Appointment Booking
- Appointment Rescheduling
- Appointment Status Tracking
- Doctor Availability Management

### 🎫 Smart Queue Management
- Automatic Token Generation
- Patient Queue Tracking
- Appointment Queue Status

### 🤖 AI Health Assistant
- Gemini AI Integration
- Multilingual Conversation
- English, Hindi and Odia Support
- Voice Input
- Text-to-Speech Responses

### 🩺 Patient Health Management
- Patient Health Timeline
- Medical Report Upload
- Prescription Management
- Patient Medical History

### 🧬 3D Anatomy Explorer
- Interactive Human Anatomy Visualization
- Body Structure Exploration

### 📊 Admin Analytics
- Hospital Analytics Dashboard
- Appointment Statistics
- Doctor and Patient Management

### 🎨 Modern User Interface
- Responsive Design
- Light Mode
- Dark Mode
- System Theme
- Modern Healthcare Dashboard

### 🔐 Account Security
- Forgot Password
- Email OTP Verification
- Password Reset

---

## 🛠️ Technology Stack

| Technology | Purpose |
|---|---|
| Python | Backend Programming |
| Flask | Web Framework |
| MySQL | Database |
| HTML5 | Web Structure |
| CSS3 | Styling |
| JavaScript | Frontend Interaction |
| Bootstrap 5 | Responsive UI |
| Gemini API | AI Health Assistant |
| Git & GitHub | Version Control |

---

## 📂 Project Structure

```text
CarePoint-Smart-Hospital/
│
├── app.py
├── requirements.txt
├── README.md
├── .gitignore
│
├── templates/
│   ├── base.html
│   ├── dashboard.html
│   ├── login.html
│   ├── register.html
│   └── ...
│
├── static/
│   ├── css/
│   ├── js/
│   └── images/
│
├── screenshots/
│   ├── home.png
│   ├── dashboard.png
│   ├── doctors.png
│   ├── appointments.png
│   ├── ai-assistant.png
│   ├── health-timeline.png
│   └── anatomy.png
│
└── ...
```

---

## ⚙️ Installation & Setup

### 1. Clone the Repository

```bash
git clone https://github.com/YOUR-USERNAME/CarePoint-Smart-Hospital.git
```

### 2. Open Project Folder

```bash
cd CarePoint-Smart-Hospital
```

### 3. Create Virtual Environment

```bash
python -m venv venv
```

### 4. Activate Virtual Environment

**Windows PowerShell:**

```powershell
.\venv\Scripts\Activate.ps1
```

### 5. Install Dependencies

```bash
pip install -r requirements.txt
```

### 6. Configure Environment Variables

Create a `.env` file in the project root directory.

Add your own configuration:

```env
SECRET_KEY=your_secret_key
DB_HOST=localhost
DB_USER=root
DB_PASSWORD=your_mysql_password
DB_NAME=smart_hospital

GEMINI_API_KEY=your_gemini_api_key

MAIL_USERNAME=your_email@gmail.com
MAIL_PASSWORD=your_gmail_app_password
MAIL_SERVER=smtp.gmail.com
MAIL_PORT=587
```

**Important:** Never upload your `.env` file or API keys to GitHub.

### 7. Configure MySQL Database

- Install and start MySQL Server.
- Create the `smart_hospital` database.
- Configure your database credentials in `.env`.
- Run the database initialization process provided by the project.

### 8. Run the Application

```bash
python app.py
```

Open your browser:

```text
http://127.0.0.1:5000
```

---

## 🌐 Languages Supported

- English
- Hindi
- Odia

---

## 🎯 Project Objective

The main objective of CarePoint is to develop a smart and user-friendly hospital management platform that improves appointment handling, patient record management, hospital workflow organization, and access to AI-powered healthcare information.

---

## 🔮 Future Enhancements

- Advanced AI-Based Medical Image Assistance
- Online Doctor Consultation
- Real-Time Notifications
- Advanced Health Analytics
- More Interactive Medical Visualizations

---

## 👨‍💻 Developer

**Developed as an MCA Major Project**

Project Name: CarePoint – Smart Hospital Management System

---

## ⚠️ Disclaimer

CarePoint is an academic software project. Its AI-generated health information is for general informational purposes only and is not a substitute for professional medical diagnosis or treatment.

---

⭐ If you find this project interesting, consider giving this repository a star!

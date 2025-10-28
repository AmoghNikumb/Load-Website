import cv2
import base64
import os
import time
import threading
import smtplib
import ssl
import requests
import json
import re
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime
from twilio.rest import Client
from langchain_core.messages import HumanMessage
from langchain_google_genai import ChatGoogleGenerativeAI

class BlynkIntegration:
    def __init__(self, auth_token):
        self.auth_token = auth_token
        self.base_url = "https://blynk.cloud/external/api"
        self.truck_count = 0
        self.violation_count = 0

    def send_truck_data(self, violation_details, is_violation=False):
        """Send truck analysis data to Blynk dashboard"""
        try:
            license_plate = self.extract_value(violation_details, 'truck_number_plate')
            truck_brand = self.extract_value(violation_details, 'truck_brand')
            load_type = self.extract_value(violation_details, 'load_type')
            load_weight = self.extract_value(violation_details, 'load_weight')
            timestamp = violation_details.get('timestamp', datetime.now().strftime("%Y-%m-%d %H:%M:%S"))

            print(f"🔍 Debug - Extracted data:")
            print(f"   License Plate: '{license_plate}'")
            print(f"   Truck Brand: '{truck_brand}'")
            print(f"   Load Type: '{load_type}'")
            print(f"   Load Weight: '{load_weight}'")

            # Update V0 (Load Weight) with manual value
            self.update_virtual_pin('V0', load_weight)

            license_plate_clean = str(license_plate)[:15] if license_plate != 'Not Available' else 'N/A'
            truck_brand_clean = str(truck_brand)[:15] if truck_brand != 'Not Available' else 'Unknown'
            load_type_clean = str(load_type)[:15] if load_type != 'Not Available' else 'Unknown'
            timestamp_clean = str(timestamp)[:19]

            updates = [
                ('V4', license_plate_clean, 'License Plate'),
                ('V5', truck_brand_clean, 'Truck Brand'),
                ('V6', load_type_clean, 'Load Type'),
                ('V9', timestamp_clean, 'Last Detection')
            ]

            success_count = 0
            for pin, value, description in updates:
                if self.update_virtual_pin(pin, value):
                    success_count += 1
                    print(f"✅ {description} updated successfully")
                else:
                    print(f"❌ Failed to update {description}")
                time.sleep(0.5)

            self.truck_count += 1
            if self.update_virtual_pin('V2', self.truck_count):
                print(f"✅ Truck count updated to {self.truck_count}")

            if is_violation:
                self.violation_count += 1
                self.update_virtual_pin('V3', self.violation_count)
                self.update_virtual_pin('V7', 1)
                self.send_notification(
                    f"🚨 OVERLOAD ALERT: {license_plate_clean}",
                    f"Violation detected at {timestamp_clean}"
                )
                threading.Timer(30.0, lambda: self.update_virtual_pin('V7', 0)).start()
                print("🚨 Violation alert sent to dashboard")
            else:
                self.update_virtual_pin('V7', 0)
                print("✅ Normal detection logged")

            self.update_virtual_pin('V8', 1)
            print(f"📊 Dashboard update completed - {success_count}/4 pins updated successfully")
            return success_count >= 3

        except Exception as e:
            print(f"❌ Blynk integration error: {e}")
            import traceback
            traceback.print_exc()
            return False

    def extract_value(self, data, key):
        """Extract value from analysis data with improved parsing"""
        if key in data and data[key] and str(data[key]).lower() not in ['unavailable', 'not available', 'unknown']:
            value = str(data[key]).strip()
            print(f"   Found direct match: '{value}'")
            return value

        possible_keys = [
            key, key.replace('_', ' '), key.replace('_', '/'), key.replace('_', '-'),
            key.lower(), key.upper(), key.title(), key.replace('_', ' ').title()
        ]
        for k in possible_keys:
            if k in data and data[k] and str(data[k]).lower() not in ['unavailable', 'not available', 'unknown']:
                value = str(data[k]).strip()
                print(f"   Found variant match '{k}': '{value}'")
                return value

        analysis = data.get('analysis_summary', '')
        if analysis:
            if key == 'truck_number_plate':
                patterns = [
                    r'([A-Z]{2}[0-9]{2}[A-Z]{2}[0-9]{4})',
                    r'([A-Z]{2}-[0-9]{2}-[A-Z]{2}-[0-9]{4})',
                    r'([A-Z]{2}\s*[0-9]{2}\s*[A-Z]{2}\s*[0-9]{4})',
                    r'(?:Number\s*Plate|Plate|License)[:\s]*([A-Z0-9\s-]{6,15})',
                ]
                for pattern in patterns:
                    matches = re.findall(pattern, analysis, re.IGNORECASE)
                    if matches:
                        plate = matches[0].strip().replace(' ', '').replace('-', '')
                        if len(plate) >= 6:
                            print(f"   Found plate via regex: '{plate}'")
                            return plate
            elif key == 'truck_brand':
                brand_patterns = [
                    r'(?:Brand|Truck\s+Brand|Company)[:\s]*([A-Za-z\s]+)',
                    r'(TATA|Mahindra|Ashok\s*Leyland|Eicher|BharatBenz|Volvo|Mercedes|Ford|Isuzu)',
                ]
                for pattern in brand_patterns:
                    matches = re.findall(pattern, analysis, re.IGNORECASE)
                    if matches:
                        brand = matches[0].strip()
                        print(f"   Found brand via regex: '{brand}'")
                        return brand

            elif key == 'load_type':
                load_patterns = [
                    r'(?:Load\s*Type|Type)[:\s]*([A-Za-z\s,]+)',
                    r'(cement|sand|gravel|coal|steel|containers?|goods|timber|machinery)',
                ]
                for pattern in load_patterns:
                    matches = re.findall(pattern, analysis, re.IGNORECASE)
                    if matches:
                        load = matches[0].strip()
                        print(f"   Found load type via regex: '{load}'")
                        return load

        print(f"   No match found for '{key}', returning default")
        return 'Not Available'

    def update_virtual_pin(self, pin, value):
        """Update a virtual pin value with improved error handling and validation"""
        try:
            if not pin or not self.auth_token:
                print(f"❌ Invalid pin or token")
                return False

            clean_value = str(value).strip()
            if len(clean_value) > 50:
                clean_value = clean_value[:50]

            endpoints_to_try = [
                f"{self.base_url}/update",
                f"{self.base_url}/get",
            ]
            for endpoint in endpoints_to_try:
                try:
                    params = {
                        'token': self.auth_token,
                        'pin': pin,
                        'value': clean_value
                    }
                    print(f"📤 Trying {endpoint} - Updating {pin} with value: '{clean_value}'")
                    response = requests.get(endpoint, params=params, timeout=10)
                    print(f"📥 Response: Status {response.status_code}, Content: '{response.text}'")
                    if response.status_code == 200:
                        response_text = response.text.strip()
                        if response_text == "200" or "success" in response_text.lower() or response_text == "":
                            print(f"✅ Successfully updated {pin}")
                            return True
                        else:
                            print(f"⚠️ Unexpected response: {response_text}")
                except requests.exceptions.RequestException as e:
                    print(f"⚠️ Request failed for {endpoint}: {e}")
                    continue

            try:
                put_url = f"{self.base_url}/update"
                headers = {'Content-Type': 'application/json'}
                data = {
                    'token': self.auth_token,
                    'pin': pin,
                    'value': clean_value
                }
                response = requests.put(put_url, json=data, headers=headers, timeout=10)
                print(f"📤 PUT request response: {response.status_code} - {response.text}")
                if response.status_code == 200:
                    return True
            except Exception as e:
                print(f"⚠️ PUT request failed: {e}")

            print(f"❌ All methods failed for pin {pin}")
            return False

        except Exception as e:
            print(f"❌ Error updating pin {pin}: {e}")
            return False

    def test_connection(self):
        """Test Blynk connection with multiple methods"""
        print("🧪 Testing Blynk connection...")
        test_success = self.update_virtual_pin('V8', 1)
        try:
            info_url = f"{self.base_url}/isHardwareConnected"
            params = {'token': self.auth_token}
            response = requests.get(info_url, params=params, timeout=5)
            print(f"🔧 Hardware connection test: {response.status_code} - {response.text}")
        except Exception as e:
            print(f"⚠️ Hardware connection test failed: {e}")
        if len(self.auth_token) != 32:
            print(f"⚠️ Warning: Token length is {len(self.auth_token)}, expected 32 characters")
        if test_success:
            print("✅ Blynk connection successful")
        else:
            print("❌ Blynk connection failed")
            print("💡 Troubleshooting tips:")
            print("   1. Check if your Blynk auth token is correct")
            print("   2. Verify that your Blynk project is running")
            print("   3. Make sure virtual pins V2-V9 are configured in your Blynk app")
            print("   4. Check your internet connection")
        return test_success

    def send_notification(self, title, message):
        """Send push notification via Blynk"""
        try:
            url = f"{self.base_url}/notify"
            params = {
                'token': self.auth_token,
                'body': f"{title}\n{message}"
            }
            response = requests.get(url, params=params, timeout=5)
            print(f"🔔 Notification sent: {response.status_code}")
            return response.status_code == 200
        except Exception as e:
            print(f"❌ Error sending notification: {e}")
            return False

    def send_heartbeat(self):
        """Send periodic heartbeat to show system is online"""
        current_time = datetime.now().strftime("%H:%M:%S")
        success = self.update_virtual_pin('V8', 1)
        if success:
            print(f"💓 Heartbeat sent at {current_time}")
        return success

class TruckMonitoringSystem:
    def __init__(self, google_api_key, email_config=None, twilio_config=None, blynk_token=None):
        os.environ["GOOGLE_API_KEY"] = google_api_key
        self.model = ChatGoogleGenerativeAI(model="gemini-2.0-flash")
        self.camera = cv2.VideoCapture(0)
        self.latest_frame = None
        self.frame_lock = threading.Lock()
        self.running = True
        self.email_config = email_config
        self.twilio_config = twilio_config
        self.twilio_client = None
        if twilio_config:
            self.twilio_client = Client(twilio_config["account_sid"], twilio_config["auth_token"])
        self.blynk_integration = None
        if blynk_token:
            self.blynk_integration = BlynkIntegration(blynk_token)
            print("📊 Blynk dashboard integration enabled")
            max_retries = 3
            for attempt in range(max_retries):
                if self.blynk_integration.test_connection():
                    print("✅ Blynk connection successful!")
                    self.start_heartbeat_timer()
                    break
                else:
                    print(f"⚠️ Connection attempt {attempt + 1} failed")
                    if attempt < max_retries - 1:
                        print("🔄 Retrying in 3 seconds...")
                        time.sleep(3)
                    else:
                        print("❌ All connection attempts failed")
        self.alert_count = 0
        print("🚗 Truck Monitoring System Initialized")
        print("📧 Email alerts:", "Enabled" if email_config else "Disabled")
        print("📱 WhatsApp alerts:", "Enabled" if twilio_config else "Disabled")
        print("📊 Blynk dashboard:", "Enabled" if blynk_token else "Disabled")

    def start_heartbeat_timer(self):
        """Start periodic heartbeat to Blynk with better error handling"""
        def heartbeat():
            if self.running and self.blynk_integration:
                success = self.blynk_integration.send_heartbeat()
                if not success:
                    print("⚠️ Heartbeat failed - connection may be lost")
                threading.Timer(30.0, heartbeat).start()
        heartbeat()

    def get_manual_weight(self):
        """Prompt user to enter truck weight manually"""
        while True:
            try:
                weight_input = input("Enter truck weight (kg): ")
                return float(weight_input)
            except ValueError:
                print("Invalid input. Please enter a numeric value.")

    def capture_and_monitor(self):
        """Continuously capture frames and display live feed"""
        print("\n🎥 Live Video Feed Started")
        print("Controls:")
        print("  - Press 'c' to capture and analyze")
        print("  - Press 'a' to auto-analyze (sends alerts)")
        print("  - Press 'd' to send test data to dashboard")
        print("  - Press 't' to test Blynk connection")
        print("  - Press 'q' to quit")
        while self.running:
            ret, frame = self.camera.read()
            if not ret:
                print("Failed to grab frame from camera. Check if webcam is connected.")
                time.sleep(1)
                continue

            with self.frame_lock:
                self.latest_frame = frame.copy()

            display_frame = frame.copy()
            cv2.putText(display_frame, "Press 'c' to analyze, 'a' for auto-alert, 'd' for test, 'q' to quit",
                       (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
            if self.blynk_integration:
                cv2.putText(display_frame, "Dashboard: ONLINE",
                           (10, 60), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
            cv2.imshow("Truck Monitoring System", display_frame)
            key = cv2.waitKey(1) & 0xFF

            if key == ord('c'):
                print("\n📸 Manual capture - Analyzing image...")
                manual_weight = self.get_manual_weight()
                analysis_result = self.analyze_vehicle_frame()
                print(f"🔍 Raw Analysis Result:\n{analysis_result}")
                self.save_vehicle_data(analysis_result)
                violation_details = self.extract_violation_details(analysis_result)
                violation_details['load_weight'] = manual_weight  # Set manual weight
                print(f"📋 Extracted Details: {violation_details}")
                is_violation = self.check_for_violations(analysis_result) or (manual_weight > LEGAL_WEIGHT_LIMIT)
                if self.blynk_integration:
                    self.blynk_integration.send_truck_data(violation_details, is_violation=is_violation)
                print(f"✅ Analysis completed and saved")

            elif key == ord('a'):
                print("\n🚨 Auto-analysis with alerts...")
                manual_weight = self.get_manual_weight()
                analysis_result = self.analyze_vehicle_frame()
                self.save_vehicle_data(analysis_result)
                violation_details = self.extract_violation_details(analysis_result)
                violation_details['load_weight'] = manual_weight  # Set manual weight
                violation_detected = self.check_for_violations(analysis_result) or (manual_weight > LEGAL_WEIGHT_LIMIT)
                if violation_detected:
                    self.send_alerts(violation_details)
                    if self.blynk_integration:
                        self.blynk_integration.send_truck_data(violation_details, is_violation=True)
                else:
                    print("✅ No violations detected")
                    if self.blynk_integration:
                        self.blynk_integration.send_truck_data(violation_details, is_violation=False)

            elif key == ord('d'):
                print("\n🧪 Sending test data to dashboard...")
                self.send_test_data_to_dashboard()

            elif key == ord('t'):
                print("\n🔧 Testing Blynk connection...")
                if self.blynk_integration:
                    self.blynk_integration.test_connection()
                else:
                    print("❌ Blynk not configured")

            elif key == ord('q'):
                self.running = False
                break

        self.camera.release()
        cv2.destroyAllWindows()

    def send_test_data_to_dashboard(self):
        """Send test data to Blynk dashboard for testing"""
        if not self.blynk_integration:
            print("❌ Blynk not configured")
            return
        test_data = {
            'truck_number_plate': 'MH12AB1234',
            'truck_brand': 'TATA',
            'load_type': 'Cement',
            'load_weight': 'Heavily Overloaded',
            'timestamp': datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            'analysis_summary': 'Test truck with heavy overload detected - License plate: MH12AB1234, Brand: TATA'
        }
        print(f"🧪 Test data: {test_data}")
        self.blynk_integration.send_truck_data(test_data, is_violation=True)
        print("✅ Test data sent to dashboard")

    def analyze_vehicle_frame(self):
        """Analyze the current frame for vehicle information with improved prompt"""
        with self.frame_lock:
            if self.latest_frame is None:
                return "No image available yet. Please wait a moment."
            frame = self.latest_frame.copy()

        _, img_buffer = cv2.imencode('.jpg', frame)
        image_data = base64.b64encode(img_buffer).decode('utf-8')

        prompt = """
        You are a truck load monitoring surveillance AI. Analyze the given image and extract key truck-related information.

        Please provide your response in the following EXACT format:
        **Truck Number Plate**: [Clearly visible plate number, e.g., MH12AB1234]
        **Truck Brand**: [Vehicle manufacturer, e.g., TATA, Mahindra, Ashok Leyland]
        **Truck Model/Type**: [Vehicle model and axle count, e.g., 6-axle container truck]
        **Color of Truck**: [Primary color of the vehicle]
        **Load Type**: [Type of cargo if visible, e.g., cement, sand, containers]
        **Load Weight**: [Choose: Normal Load, Lightly Overloaded, or Heavily Overloaded]
        **Driver Details**: [Description if driver is visible]
        **Location**: [Any location indicators visible]
        **Other Observations**: [Any additional relevant details]

        IMPORTANT INSTRUCTIONS:
        - If the number plate is visible, write it exactly as seen
        - If information is not clearly visible, write "Unavailable"
        - Be specific and accurate with visible details
        - Focus on truck-related information only
        """
        message = HumanMessage(
            content=[
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_data}"}}
            ]
        )
        try:
            response = self.model.invoke([message])
            return response.content
        except Exception as e:
            return f"Error analyzing image: {str(e)}"

    def check_for_violations(self, analysis_result):
        """Check if the analysis indicates any violations"""
        violation_keywords = [
            "overloaded", "heavily overloaded", "lightly overloaded",
            "suspicious", "violation", "excess", "exceed"
        ]
        analysis_lower = analysis_result.lower()
        return any(keyword in analysis_lower for keyword in violation_keywords)

    def extract_violation_details(self, analysis_result):
        """Extract structured violation details from analysis result with improved parsing"""
        details = {
            "analysis_summary": analysis_result,
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }
        lines = analysis_result.split('\n')
        for line in lines:
            line = line.strip()
            if ':' in line and '**' in line:
                key_part, value_part = line.split(':', 1)
                key = key_part.replace('**', '').replace('*', '').strip().lower().replace(' ', '_')
                value = value_part.strip()
                if value and value.lower() not in ['unavailable', 'not visible', 'not available']:
                    details[key] = value
                    print(f"📝 Parsed: {key} = {value}")
        return details

    def send_alerts(self, violation_details):
        """Send alerts through all configured channels"""
        truck_id = violation_details.get('truck_number_plate', 'Unknown')
        location = violation_details.get('location', 'Camera Location')
        print(f"🚨 VIOLATION DETECTED - Sending alerts for truck {truck_id}")
        if self.email_config:
            try:
                self.send_email_alert(truck_id, location, violation_details)
                print("✅ Email alert sent successfully")
            except Exception as e:
                print(f"❌ Email alert failed: {e}")
        if self.twilio_config and self.twilio_client:
            try:
                self.send_whatsapp_alert(truck_id, location, violation_details)
                print("✅ WhatsApp alert sent successfully")
            except Exception as e:
                print(f"❌ WhatsApp alert failed: {e}")

    def send_email_alert(self, truck_id, location, violation_details):
        """Send email alert with violation details"""
        self.alert_count += 1
        violation_id = f"VIO-{self.alert_count}-{truck_id}"
        sender_email = self.email_config["sender_email"]
        receiver_emails = self.email_config["receiver_emails"]
        password = self.email_config["password"]
        smtp_server = self.email_config.get("smtp_server", "smtp.gmail.com")
        port = self.email_config.get("port", 587)
        message = MIMEMultipart("alternative")
        message["Subject"] = f"🚨 TRUCK VIOLATION ALERT - {violation_id}"
        message["From"] = sender_email
        message["To"] = ", ".join(receiver_emails)
        html = f"""
        <html>
          <body>
            <h2>🚨 Truck Load Violation Alert 🚨</h2>
            <p>A truck violation has been detected by the AI monitoring system:</p>
            <table style="border-collapse: collapse; width: 100%; margin: 20px 0;">
              <tr style="background-color: #ff4444; color: white;">
                <td style="border: 1px solid #dddddd; padding: 12px; font-weight: bold;" colspan="2">
                  VIOLATION ALERT - ID: {violation_id}
                </td>
              </tr>
        """
        for key, value in violation_details.items():
            if key != 'analysis_summary':
                display_key = key.replace('_', ' ').title()
                html += f"""
              <tr>
                <td style="border: 1px solid #dddddd; padding: 8px; background-color: #f2f2f2; font-weight: bold;">
                  {display_key}
                </td>
                <td style="border: 1px solid #dddddd; padding: 8px;">
                  {value}
                </td>
              </tr>
                """
        html += f"""
            </table>
            <h3>AI Analysis Summary:</h3>
            <div style="background-color: #f9f9f9; padding: 15px; border-left: 4px solid #ff4444; margin: 10px 0;">
              <pre style="white-space: pre-wrap; font-family: Arial, sans-serif;">{violation_details.get('analysis_summary', 'No analysis available')}</pre>
            </div>
            <p><strong>⚠️ Dashboard Updated: Check Blynk monitoring system for real-time data.</strong></p>
            <p><strong>⚠️ Please take immediate action according to established protocols.</strong></p>
            <p><em>This is an automated alert from the AI Truck Monitoring System.</em></p>
          </body>
        </html>
        """
        text = f"""
🚨 TRUCK VIOLATION ALERT 🚨
Violation ID: {violation_id}
Detection Time: {violation_details.get('timestamp', 'Unknown')}

VIOLATION DETAILS:
"""
        for key, value in violation_details.items():
            if key != 'analysis_summary':
                display_key = key.replace('_', ' ').title()
                text += f"{display_key}: {value}\n"
        text += f"""
AI ANALYSIS SUMMARY:
{violation_details.get('analysis_summary', 'No analysis available')}

⚠️ Dashboard Updated: Check Blynk monitoring system for real-time data.
⚠️ Please take immediate action according to established protocols.

This is an automated alert from the AI Truck Monitoring System.
        """
        part1 = MIMEText(text, "plain")
        part2 = MIMEText(html, "html")
        message.attach(part1)
        message.attach(part2)
        context = ssl.create_default_context()
        with smtplib.SMTP(smtp_server, port) as server:
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()
            server.login(sender_email, password)
            server.sendmail(sender_email, receiver_emails, message.as_string())

    def send_whatsapp_alert(self, truck_id, location, violation_details):
        """Send WhatsApp alert with violation details"""
        self.alert_count += 1
        violation_id = f"VIO-{self.alert_count}-{truck_id}"
        message = f"*🚨 TRUCK VIOLATION ALERT 🚨*\n\n"
        message += f"*Violation ID:* {violation_id}\n"
        message += f"*Detection Time:* {violation_details.get('timestamp', 'Unknown')}\n\n"
        message += "*DETECTED DETAILS:*\n"
        for key, value in violation_details.items():
            if key not in ['analysis_summary', 'timestamp']:
                display_key = key.replace('_', ' ').title()
                message += f"*{display_key}:* {value}\n"
        message += f"\n*AI ANALYSIS:*\n_{violation_details.get('analysis_summary', 'No analysis available')}_"
        message += "\n\n📊 *Check Dashboard:* Real-time data available on Blynk monitoring system"
        message += "\n\n⚠️ *Please take immediate action according to established protocols.*"
        message += "\n\n_Automated alert from AI Truck Monitoring System_"
        for to_number in self.twilio_config["to_numbers"]:
            self.twilio_client.messages.create(
                body=message,
                from_=self.twilio_config["from_number"],
                to=to_number
            )

    def save_vehicle_data(self, data):
        """Save vehicle analysis data to file"""
        timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
        entry = f"\n[{timestamp}] - VEHICLE ANALYSIS\n{data}\n{'='*80}\n"
        with open("vehicle_monitoring_log.txt", "a", encoding='utf-8') as file:
            file.write(entry)

    def cleanup(self):
        """Clean up resources"""
        self.running = False
        if self.camera.isOpened():
            self.camera.release()
        cv2.destroyAllWindows()

# Configuration
LEGAL_WEIGHT_LIMIT = 16000  # Set your legal weight limit (kg) here
#GOOGLE_API_KEY = Your actual API key
#BLYNK_AUTH_TOKEN = Your actual Blynk auth token

email_config = {
    #"sender_email": "",
    #"receiver_emails": [""],
    #"password": "",
    "smtp_server": "smtp.gmail.com",
    "port": 587
}

twilio_config = {
    #"account_sid": "",
    #"auth_token": "",
    #"from_number": "",
    #"to_numbers": [
        #"whatsapp:+",
        
    #]
}

if __name__ == "__main__":
    # Initialize the system
    try:
        print("🚀 Starting Enhanced Truck Monitoring System with Dashboard...")
        print("=" * 60)
        monitoring_system = TruckMonitoringSystem(
            google_api_key=GOOGLE_API_KEY,
            email_config=email_config,
            twilio_config=twilio_config,
            blynk_token=BLYNK_AUTH_TOKEN
        )
        print("\n🎯 System Features:")
        print("✅ AI-powered truck analysis")
        print("✅ Real-time dashboard monitoring")
        print("✅ Multi-channel alerts (Email + WhatsApp + Dashboard)")
        print("✅ Manual weight entry enabled")
        print("✅ Authority monitoring interface")
        monitoring_system.capture_and_monitor()
    except KeyboardInterrupt:
        print("\n🛑 System interrupted by user")
    except Exception as e:
        print(f"❌ System error: {e}")
    finally:
        if 'monitoring_system' in locals():
            monitoring_system.cleanup()
        print("🔚 Truck Monitoring System shutdown complete")
        print("Thank you for using the Truck Monitoring System!")
        print("Exited successfully.")

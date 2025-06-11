import pexpect
import os
import sys
import re
from datetime import datetime
import pymysql.cursors
import glob # Needed for file operations like renaming and deleting

# --- Configuration ---
LOG_FILE = os.path.join(os.path.dirname(__file__), 'samloader_updater.log')
SAMLOADER_PATH = '/home/s4dltd/venv/bin/samloader3' # Path to samloader3 executable
FIRMWARE_DIR = '/home/s4dltd/firmwares' # Directory where firmware files are stored

# Database Configuration
DB_CONFIG = {
    'host': 'localhost', # Assuming MariaDB is on the same server
    'user': 'samfw',
    'password': '715525',
    'database': 'samfw_db',
    'charset': 'utf8mb4',
    'cursorclass': pymysql.cursors.DictCursor
}

# --- Logging Function ---
def log(message):
    timestamp = datetime.now().isoformat(timespec='seconds')
    log_message = f"[{timestamp}] {message}"
    print(f"[Python Script STDOUT]: {log_message}") # Print to stdout for Node.js to capture
    with open(LOG_FILE, 'a') as f:
        f.write(log_message + '\n')

# --- Database Functions ---
def get_db_connection():
    try:
        connection = pymysql.connect(**DB_CONFIG)
        log("Successfully connected to the database.")
        return connection
    except pymysql.Error as e:
        log(f"Database connection error: {e}")
        return None

def get_devices_from_db(connection):
    devices = []
    try:
        with connection.cursor() as cursor:
            sql = "SELECT id, model_no, region_code, imei_no, current_version FROM firmware_updates"
            cursor.execute(sql)
            result = cursor.fetchall()
            for row in result:
                devices.append({
                    'id': row['id'],
                    'model_no': row['model_no'],
                    'region_code': row['region_code'],
                    'imei_no': row['imei_no'],
                    'current_version': row['current_version'] if row['current_version'] else ''
                })
        log(f"Loaded {len(devices)} devices from the database.")
    except pymysql.Error as e:
        log(f"Error fetching devices from DB: {e}")
    return devices

def update_device_in_db(connection, device_id, current_version, firmware_filename):
    log(f"Attempting DB update for ID: {device_id}, Version: {current_version}, Filename: {firmware_filename}")
    try:
        with connection.cursor() as cursor:
            sql = """
            UPDATE firmware_updates
            SET current_version = %s, firmware_filename = %s, last_updated = NOW()
            WHERE id = %s
            """
            cursor.execute(sql, (current_version, firmware_filename, device_id))
        connection.commit()
        log(f"Database updated successfully for device ID {device_id}.")
    except pymysql.Error as e:
        log(f"Error updating device ID {device_id} in DB: {e}")
        connection.rollback() # Rollback on error

# --- Main Script Logic ---
def run_samloader_commands():
    log("Starting session...")
    child = None # Initialize child to None
    db_connection = None # Initialize db_connection to None
    try:
        # Start samloader3 process with wide terminal dimensions to prevent truncation
        child = pexpect.spawn(SAMLOADER_PATH, timeout=60, encoding='utf-8', maxread=4000, dimensions=(40, 200))
        child.expect_exact('(sl3)> ')
        log("samloader3 prompt found.")

        db_connection = get_db_connection()
        if not db_connection:
            log("Failed to establish database connection. Exiting.")
            sys.exit(1)

        devices_to_process = get_devices_from_db(db_connection)
        if not devices_to_process:
            log("No devices found in the database to process. Exiting.")
            sys.exit(0)

        # Ensure firmware directory exists
        os.makedirs(FIRMWARE_DIR, exist_ok=True)
        log(f"Firmware download directory: {FIRMWARE_DIR}")

        for device in devices_to_process:
            model = device['model_no']
            region = device['region_code']
            imei = device['imei_no']
            stored_version = device['current_version']
            device_id = device['id']

            log(f"Checking latest firmware for {model}/{region}/{imei} using 'list -l'...")
            list_cmd = f"list -l -m {model} -r {region} -i {imei}"
            child.sendline(list_cmd)
            try:
                child.expect_exact('(sl3)> ', timeout=60)
                list_response = child.before # Get the response from the list command
            except pexpect.TIMEOUT:
                log(f"Timeout checking firmware for {model}/{region}. Retrying prompt...")
                child.sendline('') # Try to get the prompt back
                try:
                    child.expect_exact('(sl3)> ', timeout=10)
                except pexpect.TIMEOUT:
                    log("CRITICAL: Could not recover samloader prompt after timeout during check. Exiting script.")
                    break # Exit loop if prompt is lost
                continue # Skip to next device

            log(f"DEBUG: Full list response for {model}/{region}:\n{list_response}") # Debug list response

            # Regex to find the version string from 'list -l' output
            version_str = None
            for line in list_response.splitlines():
                if '│' in line and 'True' in line:
                    parts = [p.strip() for p in line.split('│') if p.strip()]
                    # The version string is typically the second part in the data columns after OS Version
                    # Example: │ V(Android 15) │ S938BXXU3AYE7/S938BOXM3AYE7/... │ True │
                    if len(parts) >= 2 and re.match(r'^[A-Z0-9]{10,}/[A-Z0-9]{10,}/.*$', parts[1]):
                        version_str = parts[1]
                        break

            if not version_str:
                log(f"❌ Could not find latest version in list response for {model}/{region}.")
                # Full response for list command is already logged above
                continue # Skip to next device

            log(f"Latest version for {model}/{region}: {version_str}")
            log(f"Stored version for {model}/{region}: {stored_version}")


            # Determine if we need to proceed with download or just update DB for already present file
            should_update_db = False # Flag to control DB update later

            if version_str == stored_version and version_str:
                log(f"✔️ {model}/{region} is already up to date in DB ({version_str}).")
                # Even if up to date, we might need to update filename/last_updated if they're missing
                # We'll set this to true, and skip the download attempt.
                should_update_db = True
            else:
                log(f"🟡 New version detected or stored version is empty for {model}/{region}. Attempting download...")
                download_cmd = f"download -m {model} -r {region} -i {imei} -o {FIRMWARE_DIR} --decrypt \"{version_str}\""
                child.sendline(download_cmd)
                try:
                    child.expect_exact('(sl3)> ', timeout=3600) # 1 hour timeout for download
                    response = child.before # Get content from the child object
                    log(f"DEBUG: Full samloader3 response for download command:\n{response}") # DEBUG download response
                except pexpect.TIMEOUT:
                    log(f"❌ Download command timed out for {model}. Output so far:\n{child.before}")
                    child.sendline('') # Try to get the prompt back
                    try:
                        child.expect_exact('(sl3)> ', timeout=10)
                    except pexpect.TIMEOUT:
                        log("CRITICAL: Could not recover samloader prompt after timeout. Exiting script.")
                        break
                    continue

                # Check download response for success or 'already exists' messages
                if (("Download completed" in response) or ("Done." in response) or ("Successfully" in response) or
                    ("Firmware already exists in destination folder." in response) or
                    ("Skipping download, file present." in response) or
                    ("already exists, skipping." in response) or
                    ("firmware is already available." in response)):
                    log(f"✅ Download/Decryption reported success or file already exists for {model}/{region}.")
                    should_update_db = True
                else:
                    log(f"❌ Download or Decryption reported failure for {model}/{region}. Output:\n{response}")
                    # If download/decryption explicitly failed, we do not update DB for this entry
                    should_update_db = False


            # --- Post-Download/Status Processing and DB Update ---
            if should_update_db:
                log(f"Initiating DB update for {model}/{region}...")
                
                # Derive filename for the database.
                # Use the last component of the version string, e.g., S926BXXU6BYC4 from the full path
                # samloader3 tends to remove hyphens from model in filenames, so model.replace('-', '')
                derived_filename = f"{model.replace('-', '')}_{version_str.split('/')[-1]}.zip"
                log(f"DEBUG: Derived filename: {derived_filename}")

                # Pattern to find the actual downloaded file (might have .zip. extension)
                # Use glob.glob to find potential files matching the derived name, even with trailing dot
                glob_pattern = os.path.join(FIRMWARE_DIR, f"{model.replace('-', '')}_{version_str.split('/')[-1]}*.zip*")
                found_files = glob.glob(glob_pattern)
                log(f"DEBUG: Glob pattern used: {glob_pattern}")
                log(f"DEBUG: Files found by glob: {found_files}")
                
                actual_firmware_filename = derived_filename # Start with derived as a fallback

                for fpath in found_files:
                    if fpath.endswith(".zip."):
                        new_fpath = fpath[:-1] # Strip the trailing dot
                        try:
                            os.rename(fpath, new_fpath)
                            log(f"Renamed '{os.path.basename(fpath)}' to '{os.path.basename(new_fpath)}'")
                            actual_firmware_filename = os.path.basename(new_fpath)
                            break # Assume only one relevant file for this version after rename
                        except OSError as e:
                            log(f"Error renaming file {fpath} to {new_fpath}: {e}")
                            actual_firmware_filename = os.path.basename(fpath) # Fallback if rename fails
                    elif fpath.endswith(".zip"):
                        actual_firmware_filename = os.path.basename(fpath)
                        break # Found a .zip file, use it and stop checking
                
                # If after checking, no actual file was found or renamed, use the derived name as a fallback
                if not actual_firmware_filename and derived_filename: # If nothing was found, but we have a derived name
                    actual_firmware_filename = derived_filename
                    log(f"DEBUG: No actual file found/renamed, falling back to derived filename: {actual_firmware_filename}")
                elif actual_firmware_filename:
                    log(f"DEBUG: Determined actual firmware filename for DB: {actual_firmware_filename}")
                else:
                    log(f"WARNING: Could not determine firmware filename for DB. Setting to empty string.")
                    actual_firmware_filename = "" # Fallback if derivation also fails or no file is expected

                # Delete the .enc4 file if it exists and was a successful download/decryption
                # It would be named like the original zip, but with .enc4
                enc4_pattern = os.path.join(FIRMWARE_DIR, f"{model.replace('-', '')}_{version_str.split('/')[-1]}*.enc4")
                enc4_files = glob.glob(enc4_pattern)
                log(f"DEBUG: Enc4 glob pattern used: {enc4_pattern}")
                log(f"DEBUG: Enc4 files found: {enc4_files}")

                for enc4_file_path in enc4_files:
                    try:
                        os.remove(enc4_file_path)
                        log(f"Cleaned up .enc4 file: {os.path.basename(enc4_file_path)}")
                    except OSError as e:
                        log(f"Error deleting .enc4 file {os.path.basename(enc4_file_path)}: {e}")

                # Update the database with the latest version and determined filename
                update_device_in_db(db_connection, device_id, version_str, actual_firmware_filename)

            else:
                log(f"DB update skipped for {model}/{region} due to explicit download failure.")
        
        log("Finished processing all devices.")

    except pexpect.ExceptionPexpect as e:
        log(f"Pexpect error: {e}")
    except pymysql.Error as e:
        log(f"Database error during processing: {e}")
    except Exception as e:
        log(f"An unexpected error occurred: {e}. Traceback: {sys.exc_info()}") # Added traceback info
    finally:
        if child:
            try:
                child.sendline('exit') # Exit samloader3 gracefully
                child.expect(pexpect.EOF, timeout=10) # Wait for it to close
            except pexpect.ExceptionPexpect:
                log("Failed to gracefully exit samloader3. It might already be gone.")
            child.close()
            if child.isalive():
                log("samloader3 process did not terminate.")
        if db_connection:
            db_connection.close()
            log("Database connection closed.")
        log("Script finished.")

if __name__ == '__main__':
    # Ensure FIRMWARE_DIR exists
    os.makedirs(FIRMWARE_DIR, exist_ok=True)
    log("samloader_updater.py script started.")
    run_samloader_commands()

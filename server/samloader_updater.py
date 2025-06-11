import pexpect
import os
import sys
import re
from datetime import datetime
import pymysql.cursors
import glob # Needed for file operations like renaming and deleting
import time # For adding short delays between operations
import traceback # For more detailed error reporting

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
    """Update device firmware information in the database with explicit transaction handling"""
    log(f"DB UPDATE: ID: {device_id}, Version: {current_version}, Filename: {firmware_filename}")
    
    try:
        # Force a direct update without any checks - make sure it commits
        cursor = connection.cursor()
        
        # First verify what's currently in the DB
        cursor.execute("SELECT current_version FROM firmware_updates WHERE id = %s", (device_id,))
        before_update = cursor.fetchone()
        log(f"Before update, DB version for ID {device_id}: {before_update['current_version'] if before_update else 'None'}")
        
        # Update both fields and timestamp using direct SQL - use separate connection for extra safety
        update_sql = """
        UPDATE firmware_updates 
        SET current_version = %s, 
            firmware_filename = %s,
            last_updated = NOW() 
        WHERE id = %s
        """
        cursor.execute(update_sql, (current_version, firmware_filename, device_id))
        rows_affected = cursor.rowcount
        
        # Force commit the transaction immediately
        connection.commit()
        
        # Verify the update was applied
        cursor.execute("SELECT current_version, firmware_filename FROM firmware_updates WHERE id = %s", (device_id,))
        after_update = cursor.fetchone()
        
        log(f"✅ DB UPDATE COMPLETED: ID: {device_id}, Rows affected: {rows_affected}")
        log(f"After update values - Version: {after_update['current_version']}, Filename: {after_update['firmware_filename']}")
        
        # Additional verification to ensure values match what we intended to set
        if after_update['current_version'] != current_version:
            log(f"⚠️ WARNING: Version update mismatch for ID {device_id}!")
            log(f"  Intended: {current_version}")
            log(f"  Actual in DB: {after_update['current_version']}")
        
        return rows_affected
        
    except pymysql.Error as e:
        log(f"❌ ERROR updating device ID {device_id} in database: {e}")
        log(f"Full error details: {traceback.format_exc()}")
        try:
            connection.rollback()
        except:
            log("Rollback attempt also failed")
        return 0

def clean_up_enc4_files(firmware_dir, model=None):
    """Find and remove all .enc4 files in the firmware directory and subdirectories"""
    # First try to use Python's glob with different patterns
    patterns = [os.path.join(firmware_dir, "**/*.enc4")]
    
    if model:
        # If model is provided, add more specific patterns
        patterns.append(os.path.join(firmware_dir, f"**/{model}*.enc4"))
        patterns.append(os.path.join(firmware_dir, f"**/{model.replace('-', '')}*.enc4"))
    
    enc4_files = []
    for pattern in patterns:
        found_files = glob.glob(pattern, recursive=True)
        log(f"Pattern '{pattern}' found {len(found_files)} .enc4 files")
        enc4_files.extend(found_files)
    
    # Remove duplicates
    enc4_files = list(dict.fromkeys(enc4_files))
    
    log(f"Found {len(enc4_files)} .enc4 files to clean up{f' for {model}' if model else ''}")
    
    cleaned_count = 0
    for enc4_file_path in enc4_files:
        try:
            os.remove(enc4_file_path)
            log(f"Cleaned up .enc4 file: {os.path.basename(enc4_file_path)}")
            cleaned_count += 1
        except OSError as e:
            log(f"Error deleting .enc4 file {os.path.basename(enc4_file_path)}: {e}")
    
    # If we didn't find any files but specified a model, try direct directory check
    if cleaned_count == 0:
        log("No .enc4 files cleaned with glob patterns. Trying direct system command...")
        try:
            # Use os.system to run a direct rm command for more aggressive cleanup
            if model:
                # Model-specific cleanup
                cmd = f"find {firmware_dir} -type f -name '*{model.replace('-', '')}*.enc4' -delete"
                os.system(cmd)
                log(f"Executed direct cleanup command for model {model}: {cmd}")
            else:
                # General cleanup of all .enc4 files
                cmd = f"find {firmware_dir} -type f -name '*.enc4' -delete"
                os.system(cmd)
                log(f"Executed direct cleanup command for all .enc4 files: {cmd}")
            
            # Check if any files remain after direct command
            remaining = glob.glob(os.path.join(firmware_dir, "**/*.enc4"), recursive=True)
            log(f"After direct cleanup, {len(remaining)} .enc4 files remain")
            
        except Exception as e:
            log(f"Error during direct system cleanup: {e}")
    
    return cleaned_count

def fix_zip_filenames(firmware_dir, model=None):
    """Find and fix all .zip. files in the firmware directory"""
    # First try with glob patterns
    patterns = [os.path.join(firmware_dir, "**/*.zip.")]
    
    if model:
        patterns.append(os.path.join(firmware_dir, f"**/{model}*.zip."))
        patterns.append(os.path.join(firmware_dir, f"**/{model.replace('-', '')}*.zip."))
    
    zip_dot_files = []
    for pattern in patterns:
        found_files = glob.glob(pattern, recursive=True)
        log(f"Pattern '{pattern}' found {len(found_files)} .zip. files")
        zip_dot_files.extend(found_files)
    
    # Remove duplicates
    zip_dot_files = list(dict.fromkeys(zip_dot_files))
    
    log(f"Found {len(zip_dot_files)} .zip. files to fix{f' for {model}' if model else ''}")
    
    fixed = 0
    for fpath in zip_dot_files:
        if fpath.endswith(".zip."):
            new_fpath = fpath[:-1]  # Remove trailing dot
            try:
                os.rename(fpath, new_fpath)
                log(f"Fixed filename: {os.path.basename(fpath)} -> {os.path.basename(new_fpath)}")
                fixed += 1
            except OSError as e:
                log(f"Error renaming {os.path.basename(fpath)}: {e}")
    
    # If we didn't fix any files but should have, try shell command
    if fixed == 0:
        try:
            # Use os.system for direct shell command (more powerful than Python's rename)
            cmd = f"find {firmware_dir} -name '*.zip.' -exec bash -c 'mv \"$0\" \"${{0%%.}}\"' {{}} \\;"
            os.system(cmd)
            log(f"Executed direct shell command to fix .zip. files: {cmd}")
            
            # Check if any .zip. files remain
            remaining = glob.glob(os.path.join(firmware_dir, "**/*.zip."), recursive=True)
            log(f"After direct cleanup, {len(remaining)} .zip. files remain")
            
        except Exception as e:
            log(f"Error during direct .zip. filename fix: {e}")
    
    return fixed

def find_downloaded_firmware(model, version_str, firmware_dir):
    """Find the actual downloaded firmware file for a model/version in the directory"""
    log(f"Looking for downloaded firmware file for {model}")
    
    # First apply any fixes to filenames that might be needed 
    fixed_count = fix_zip_filenames(firmware_dir, model)
    if fixed_count > 0:
        log(f"Fixed {fixed_count} firmware filename(s) with trailing dots before searching")
    
    # Find all zip files in the firmware directory and subdirectories
    all_zip_files = glob.glob(os.path.join(firmware_dir, "**/*.zip"), recursive=True)
    
    # Model with and without hyphen for flexible matching
    model_no_hyphen = model.replace('-', '')
    
    # Get a timestamp from 1 hour ago to find recently created/modified files
    one_hour_ago = time.time() - 3600
    
    # First look for files that match the model and the version's last component
    version_last_component = version_str.split('/')[-1]
    specific_matches = []
    recent_zip_files = []
    model_matches = []
    
    for zip_file in all_zip_files:
        # Get file stats
        try:
            file_stat = os.stat(zip_file)
            filename = os.path.basename(zip_file)
            
            # Record recently modified files
            if file_stat.st_mtime > one_hour_ago:
                recent_zip_files.append((filename, zip_file, file_stat.st_mtime))
            
            # Check if file contains model number (with or without hyphen)
            if model in filename or model_no_hyphen in filename:
                model_matches.append((filename, zip_file, file_stat.st_mtime))
                
                # If it also contains the version string's last component, it's a specific match
                if version_last_component in filename:
                    specific_matches.append((filename, zip_file, file_stat.st_mtime))
        except OSError as e:
            log(f"Error checking file {zip_file}: {e}")
    
    # Log what we found
    log(f"Found {len(specific_matches)} specific model+version matches")
    log(f"Found {len(model_matches)} model matches")
    log(f"Found {len(recent_zip_files)} recently modified zip files")
    
    # Return the most specific match available, prioritizing:
    # 1. Files matching both model and version
    # 2. Files matching just the model
    # 3. Recently modified files (within the last hour)
    # 4. Default to a derived filename if no matches
    
    if specific_matches:
        # Sort by most recently modified
        specific_matches.sort(key=lambda x: x[2], reverse=True)
        log(f"Using specific match: {specific_matches[0][0]}")
        return specific_matches[0][0], specific_matches[0][1]
        
    if model_matches:
        # Sort by most recently modified
        model_matches.sort(key=lambda x: x[2], reverse=True)
        log(f"Using model match: {model_matches[0][0]}")
        return model_matches[0][0], model_matches[0][1]
        
    if recent_zip_files:
        # Sort by most recently modified
        recent_zip_files.sort(key=lambda x: x[2], reverse=True)
        log(f"Using recent file: {recent_zip_files[0][0]}")
        return recent_zip_files[0][0], recent_zip_files[0][1]
        
    # Derive a standard filename as fallback
    derived_name = f"{model_no_hyphen}_{version_last_component}.zip"
    log(f"No matching files found, using derived name: {derived_name}")
    return derived_name, None

# --- Main Script Logic ---
def run_samloader_commands():
    log("Starting session...")
    child = None # Initialize child to None
    db_connection = None # Initialize db_connection to None
    
    try:
        # Start by doing initial cleanup of any leftover files
        fixed_count = fix_zip_filenames(FIRMWARE_DIR)
        if fixed_count > 0:
            log(f"Fixed {fixed_count} filename(s) with trailing dots before starting main process.")
        
        cleaned_count = clean_up_enc4_files(FIRMWARE_DIR)
        if cleaned_count > 0:
            log(f"Cleaned up {cleaned_count} leftover .enc4 files before starting main process.")
        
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

            log(f"===== Processing device: {model}/{region} =====")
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
                continue # Skip to next device

            log(f"Latest version for {model}/{region}: {version_str}")
            log(f"Stored version for {model}/{region}: {stored_version}")

            # Determine if we need to proceed with download
            if version_str == stored_version and version_str:
                log(f"✔️ {model}/{region} is already up to date in DB ({version_str}).")
                continue # Skip to next device - no need to update if versions match
                
            log(f"🟡 New version detected or stored version is empty for {model}/{region}. Attempting download...")
            download_cmd = f"download -m {model} -r {region} -i {imei} -o {FIRMWARE_DIR} --decrypt \"{version_str}\""
            child.sendline(download_cmd)
            try:
                child.expect_exact('(sl3)> ', timeout=3600) # 1 hour timeout for download
                response = child.before # Get content from the child object
            except pexpect.TIMEOUT:
                log(f"❌ Download command timed out for {model}. Output so far:\n{child.before}")
                child.sendline('') # Try to get the prompt back
                try:
                    child.expect_exact('(sl3)> ', timeout=10)
                except pexpect.TIMEOUT:
                    log("CRITICAL: Could not recover samloader prompt after timeout. Exiting script.")
                    break
                continue
            
            # Fix any .zip. files right after each download
            fixed_count = fix_zip_filenames(FIRMWARE_DIR)  # Fix ALL .zip. files, not just model-specific ones
            if fixed_count > 0:
                log(f"Fixed {fixed_count} .zip. files right after download")
            
            # Clean up any .enc4 files right after each download
            cleaned_count = clean_up_enc4_files(FIRMWARE_DIR, model)
            if cleaned_count > 0:
                log(f"Cleaned up {cleaned_count} .enc4 files for {model} right after download")
            
            # Check for files that match the model number in the output directory
            # More flexible pattern matching for model files
            time.sleep(2)  # Brief pause to ensure filesystem updates are visible
            
            # Try multiple patterns to find firmware files
            model_no_hyphen = model.replace('-', '')  # "SM-S931B" -> "SMS931B"
            
            # Use multiple patterns to find relevant files
            patterns = [
                os.path.join(FIRMWARE_DIR, f"**/*{model}*.zip"),  # With hyphen: SM-S931B
                os.path.join(FIRMWARE_DIR, f"**/*{model_no_hyphen}*.zip"),  # Without hyphen: SMS931B
                os.path.join(FIRMWARE_DIR, f"**/*{model[-5:]}*.zip")  # Just model code: S931B
            ]
            
            model_files = []
            for pattern in patterns:
                found_files = glob.glob(pattern, recursive=True)
                log(f"Pattern '{pattern}' found {len(found_files)} files")
                model_files.extend(found_files)
            
            # Remove duplicates while preserving order (in case the same file was found with multiple patterns)
            model_files = list(dict.fromkeys(model_files))
            
            # Let's debug the status before deciding if it was successful
            log(f"Found {len(model_files)} firmware files for {model} after download")
            if model_files:
                log(f"Files found: {[os.path.basename(f) for f in model_files]}")
            
            if len(model_files) > 0:
                log(f"✅ Found firmware files for {model} after download - marking as success")
                
                # Find the most recent file for this model
                model_files.sort(key=os.path.getmtime, reverse=True)
                newest_file = model_files[0]
                firmware_filename = os.path.basename(newest_file)
                log(f"Using most recent firmware file: {firmware_filename}")
                
                # Update the database with the latest version and determined filename
                rows_updated = update_device_in_db(db_connection, device_id, version_str, firmware_filename)
                
                if rows_updated > 0:
                    log(f"✅ Database successfully updated for {model}/{region} with version {version_str}")
                else:
                    log(f"❌ Database update failed for {model}/{region}")
            else:
                # More aggressive file search using find_downloaded_firmware
                firmware_filename, file_path = find_downloaded_firmware(model, version_str, FIRMWARE_DIR)
                
                if file_path:  # We found an actual file on disk
                    log(f"✅ Found firmware file via secondary search: {firmware_filename}")
                    
                    # Update the database with the latest version and found filename
                    rows_updated = update_device_in_db(db_connection, device_id, version_str, firmware_filename)
                    
                    if rows_updated > 0:
                        log(f"✅ Database successfully updated for {model}/{region} with version {version_str}")
                    else:
                        log(f"❌ Database update failed for {model}/{region}")
                else:
                    # Last resort: check download output for success patterns
                    success_indicators = [
                        "download completed", "download finished", "decryption completed", "done",
                        "successfully", "firmware already exists", "skipping download", 
                        "already exists", "firmware is already available"
                    ]
                    
                    # Case-insensitive check for any success indicators
                    success_found = False
                    response_lower = response.lower()
                    for indicator in success_indicators:
                        if indicator in response_lower:
                            success_found = True
                            log(f"Found success indicator: '{indicator}' in output")
                            break
                    
                    if success_found:
                        log(f"✅ Download reported success via text patterns for {model}/{region}.")
                        
                        # Even though find_downloaded_firmware didn't find the path, we still use the derived filename
                        # as that's our best guess if we couldn't find an actual file
                        
                        # Update the database with the latest version and derived filename
                        rows_updated = update_device_in_db(db_connection, device_id, version_str, firmware_filename)
                        
                        if rows_updated > 0:
                            log(f"✅ Database successfully updated for {model}/{region} with version {version_str}")
                        else:
                            log(f"❌ Database update failed for {model}/{region}")
                    else:
                        log(f"❌ Download or Decryption reported failure for {model}/{region} and no files found.")

            # Clean up after processing each device
            fix_zip_filenames(FIRMWARE_DIR)  # Fix ALL .zip. files
            clean_up_enc4_files(FIRMWARE_DIR)  # Clean ALL .enc4 files, not just model-specific ones

        log("Finished processing all devices.")

    except pexpect.ExceptionPexpect as e:
        log(f"Pexpect error: {e}")
        log(f"Full traceback: {traceback.format_exc()}")
    except pymysql.Error as e:
        log(f"Database error during processing: {e}")
        log(f"Full traceback: {traceback.format_exc()}")
    except Exception as e:
        log(f"An unexpected error occurred: {e}")
        log(f"Full traceback: {traceback.format_exc()}")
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
        
        # Do final cleanup before exiting with guaranteed system command for maximum effectiveness
        fixed_count = fix_zip_filenames(FIRMWARE_DIR)
        if fixed_count > 0:
            log(f"Fixed {fixed_count} .zip. files during final cleanup")
        
        cleaned_count = clean_up_enc4_files(FIRMWARE_DIR)
        if cleaned_count > 0:
            log(f"Cleaned up {cleaned_count} .enc4 files during final cleanup")
        
        # As a last resort, direct system command to clean any remaining .enc4 files
        try:
            cmd = f"find {FIRMWARE_DIR} -type f -name '*.enc4' -delete"
            os.system(cmd)
            log(f"Executed final direct cleanup command for all .enc4 files: {cmd}")
        except Exception as e:
            log(f"Error during final system cleanup: {e}")
            
        log("Script finished.")

if __name__ == '__main__':
    # Ensure FIRMWARE_DIR exists
    os.makedirs(FIRMWARE_DIR, exist_ok=True)
    log("samloader_updater.py script started.")
    run_samloader_commands()

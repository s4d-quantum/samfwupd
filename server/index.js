const express = require('express');
const cors = require('cors');
const { spawn } = require('child_process');
const path = require('path');
const mysql = require('mysql2/promise'); // Using promise-based version

const app = express();
const PORT = process.env.PORT || 3000;
const FIRMWARE_DIR = '/home/s4dltd/firmwares'; // Directory where firmware files are stored

// Database Configuration
const dbConfig = {
    host: 'localhost', // Keep as localhost since Node.js and MariaDB are on the same server
    user: 'samfw',
    password: '715525',
    database: 'samfw_db'
};

// CORS configuration (allow requests from your Vite frontend)
// We need to allow both the IP and the domain name for the frontend
app.use(cors({
    origin: [
        'http://gaspoweredcat.uk:5173', // Your domain-based frontend URL
        'http://216.205.173.69:5173'   // Your IP-based frontend URL
    ]
}));

app.use(express.json()); // For parsing JSON request bodies

// Middleware to serve static firmware files
app.use('/firmwares', express.static(FIRMWARE_DIR));
console.log(`Serving firmware files from: ${FIRMWARE_DIR} at /firmwares`);

// Function to get a DB connection pool
let pool;
async function getDbPool() {
    if (!pool) {
        pool = mysql.createPool(dbConfig);
        console.log('Database connection pool created.');
    }
    return pool;
}

// API endpoint to get device data from the database
app.get('/api/devices', async (req, res) => {
    try {
        const dbPool = await getDbPool();
        const [rows] = await dbPool.execute('SELECT id, model_no, region_code, imei_no, current_version, firmware_filename, last_updated FROM firmware_updates');

        // Format last_updated to be more readable if it's a valid Date object
        const formattedRows = rows.map(row => {
            // Check if it's a Date object AND if it's a valid date value
            if (row.last_updated instanceof Date && !isNaN(row.last_updated.getTime())) {
                row.last_updated = row.last_updated.toISOString().split('T')[0]; // Format as YYYY-MM-DD
            } else {
                // If it's null, or an invalid date, set it to an empty string or null for display
                row.last_updated = ''; // Or null, depending on your frontend's preference
            }
            return row;
        });

        res.json(formattedRows);
    } catch (error) {
        console.error('Error fetching devices from database:', error);
        res.status(500).json({ error: 'Failed to fetch device data' });
    }
});


// API endpoint to trigger the Python script
app.post('/api/update-firmware', (req, res) => {
    console.log('Triggering firmware update script...');
    const pythonScriptPath = path.join(__dirname, 'samloader_updater.py');

    const pythonProcess = spawn('python3', [pythonScriptPath]);

    let scriptOutput = '';
    let scriptError = '';

    pythonProcess.stdout.on('data', (data) => {
        scriptOutput += data.toString();
        // Log Python script output to Node.js console
        console.log(`[Python Script STDOUT]: ${data.toString().trim()}`);
    });

    pythonProcess.stderr.on('data', (data) => {
        scriptError += data.toString();
        console.error(`[Python Script STDERR]: ${data.toString().trim()}`);
    });

    pythonProcess.on('close', (code) => {
        console.log(`Python script exited with code ${code}`);
        if (code === 0) {
            res.json({ message: 'Firmware update script executed successfully.' });
        } else {
            console.error('Python script error output:', scriptError);
            res.status(500).json({ error: 'Firmware update script failed.', details: scriptError });
        }
    });

    pythonProcess.on('error', (err) => {
        console.error('Failed to start Python script:', err);
        res.status(500).json({ error: 'Failed to start firmware update script.', details: err.message });
    });
});

app.listen(PORT, async () => {
    console.log(`Server running on http://localhost:${PORT}`);
    console.log(`Ensure the React development server is also running on its port (e.g., 5173).`);
    // Initial connection pool creation
    await getDbPool();
    console.log("Database connection pool initialized.");
});

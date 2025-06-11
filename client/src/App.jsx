import React, { useState, useEffect, useCallback } from 'react';
import DeviceTable from './components/DeviceTable'; // Assuming DeviceTable.jsx is still used
import './App.css'; // Your CSS file

function App() {
    // State variables for managing data, loading, and errors
    const [devices, setDevices] = useState([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState(null);
    const [isUpdating, setIsUpdating] = useState(false);
    const [updateMessage, setUpdateMessage] = useState('');

    // Function to fetch device data from the Node.js backend
    // useCallback memoizes this function, preventing unnecessary re-creations
    const fetchDevices = useCallback(async () => {
        setLoading(true); // Set loading state to true before fetching
        setError(null);   // Clear any previous errors

        try {
            // Fetch devices from the backend API endpoint
            // Ensure this URL points to your Node.js backend on port 3000
            const response = await fetch('http://gaspoweredcat.uk:3000/api/devices');

            if (!response.ok) {
                // If the HTTP response is not OK (e.g., 404, 500), throw an error
                throw new Error(`HTTP error! status: ${response.status}`);
            }

            const data = await response.json(); // Parse the JSON response
            setDevices(data); // Update the devices state with fetched data
        } catch (err) {
            // Catch any errors during the fetch operation
            console.error("Error fetching devices:", err);
            setError("Error fetching devices: " + err.message); // Set error message
        } finally {
            setLoading(false); // Set loading state to false after fetch completes
        }
    }, []); // Empty dependency array means this function is created once

    // useEffect hook to fetch data when the component mounts
    // It also sets up an interval to poll for updates periodically
    useEffect(() => {
        fetchDevices(); // Initial fetch when the component mounts

        // Poll for updates every 30 seconds to keep the data fresh
        const intervalId = setInterval(fetchDevices, 30000);

        // Cleanup function: clear the interval when the component unmounts
        return () => clearInterval(intervalId);
    }, [fetchDevices]); // Depend on fetchDevices to re-run if it changes (unlikely due to useCallback)

    // Function to handle the "Run Full Update" button click
    const handleUpdateAll = async () => {
        // Prevent multiple updates from being triggered simultaneously
        if (isUpdating) {
            setUpdateMessage('Update already in progress. Please wait.');
            return;
        }

        setIsUpdating(true); // Set updating state to true
        setUpdateMessage('Starting firmware update process...'); // Provide immediate feedback to user

        try {
            // Send a POST request to the backend's update endpoint
            // IMPORTANT:
            // 1. Correct URL: Must point to your Node.js backend on port 3000
            // 2. Correct Endpoint: /api/update-firmware as defined in index.js
            // 3. Correct Method: POST, as expected by the backend
            const response = await fetch('http://gaspoweredcat.uk:3000/api/update-firmware', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                },
                // If you needed to send any data to the backend, it would go here:
                // body: JSON.stringify({ /* some data */ }),
            });

            if (!response.ok) {
                // If the backend returns a non-2xx status, try to parse its error message
                const errorData = await response.json().catch(() => null); // Safely attempt JSON parsing
                throw new Error(`HTTP error! status: ${response.status} - ${errorData?.error || response.statusText}`);
            }

            const data = await response.json(); // Parse the successful response
            setUpdateMessage(data.message); // Display success message from backend

            // After the update is initiated on the server, re-fetch devices
            // to show any changes that might have occurred during the update cycle.
            // Awaiting ensures the data is fetched before the message is cleared.
            await fetchDevices();
        } catch (updateError) {
            // Catch any errors during the update initiation
            setUpdateMessage(`Error initiating update: ${updateError.message}`);
            console.error('Error initiating update:', updateError);
        } finally {
            setIsUpdating(false); // Reset updating state
            // Optionally, clear update message after a short delay
            // setTimeout(() => setUpdateMessage(''), 5000);
        }
    };

    return (
        <div className="dashboard-container">
            <h1>Samsung Firmware Dashboard</h1>

            <div className="action-buttons">
                <button
                    onClick={handleUpdateAll}
                    disabled={isUpdating} // Disable button while update is in progress
                    className="update-all"
                >
                    {isUpdating ? 'Updating...' : 'Run Full Update'}
                </button>
                {/* Display update status messages */}
                {updateMessage && <span className="status-message">{updateMessage}</span>}
            </div>

            {/* Conditional rendering based on loading, error, and data presence */}
            {loading ? (
                <p>Loading devices...</p>
            ) : error ? (
                <p className="error-message">{error}</p> // Use a specific class for error messages
            ) : devices.length === 0 ? (
                <p>No devices found. Add some to the database!</p>
            ) : (
                <DeviceTable devices={devices} />
            )}
        </div>
    );
}

export default App;

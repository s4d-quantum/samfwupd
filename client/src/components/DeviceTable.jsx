// client/src/components/DeviceTable.jsx
import React from 'react';

const DeviceTable = ({ devices }) => {
    return (
        <table>
            <thead>
                <tr>
                    <th>Model Number</th>
                    <th>Region Code</th>
                    <th>Current Version</th>
                    <th>Last Updated</th>
                </tr>
            </thead>
            <tbody>
                {devices.map((device, index) => (
                    <tr key={index}>
                        <td>{device.model_no}</td>
                        <td>{device.region_code}</td>
                        <td>
                            {device.firmware_filename && device.firmware_filename !== 'None' ? (
                                <a
                                    href={`/firmwares/${device.firmware_filename}`} // Link to the Node.js static server
                                    className="firmware-link"
                                    download // Suggests browser to download the file
                                >
                                    {device.current_version || 'N/A'}
                                </a>
                            ) : (
                                device.current_version || 'N/A'
                            )}
                        </td>
                        <td>{device.last_updated || 'Never'}</td>
                    </tr>
                ))}
            </tbody>
        </table>
    );
};

export default DeviceTable;

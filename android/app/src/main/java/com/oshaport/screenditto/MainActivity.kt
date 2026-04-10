package com.oshaport.screenditto

import android.app.Activity
import android.os.Bundle
import android.widget.Button
import android.widget.TextView
import android.graphics.Color
import java.net.Socket
import java.io.PrintWriter
import java.io.BufferedReader
import java.io.InputStreamReader
import kotlin.concurrent.thread

class MainActivity : Activity() {

    private lateinit var statusText: TextView
    private lateinit var toggleButton: Button
    private lateinit var setupInstructions: TextView

    private var isConnected = false
    private var trafficAllowed = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        statusText = findViewById(R.id.statusText)
        toggleButton = findViewById(R.id.toggleButton)
        setupInstructions = findViewById(R.id.setupInstructions)

        toggleButton.setOnClickListener {
            thread {
                if (trafficAllowed) {
                    sendCommand("set_traffic_off")
                } else {
                    sendCommand("set_traffic_on")
                }
                updateStatus()
            }
        }

        // Poll status every 2 seconds
        thread {
            while (true) {
                updateStatus()
                Thread.sleep(2000)
            }
        }
    }

    private fun updateStatus() {
        val statusStr = sendCommand("status")
        runOnUiThread {
            if (statusStr.startsWith("error:")) {
                isConnected = false
                statusText.text = "Shell Server: NOT RUNNING"
                statusText.setTextColor(Color.parseColor("#f87171"))
                toggleButton.isEnabled = false
                toggleButton.text = "Error: Unreachable"
                toggleButton.setBackgroundResource(R.drawable.btn_disabled)
                setupInstructions.visibility = android.view.View.VISIBLE
            } else {
                isConnected = true
                statusText.text = "Shell Server: ACTIVE"
                statusText.setTextColor(Color.parseColor("#10b981"))
                toggleButton.isEnabled = true
                setupInstructions.visibility = android.view.View.GONE

                if (statusStr == "active") {
                    trafficAllowed = true
                    toggleButton.text = "Disable PC Connections"
                    toggleButton.setBackgroundResource(R.drawable.btn_red)
                } else {
                    trafficAllowed = false
                    toggleButton.text = "Enable PC Connections"
                    toggleButton.setBackgroundResource(R.drawable.btn_green)
                }
            }
        }
    }

    private fun sendCommand(cmd: String): String {
        return try {
            Socket("127.0.0.1", 8003).use { socket ->
                socket.soTimeout = 2000
                val out = PrintWriter(socket.getOutputStream(), true)
                val reader = BufferedReader(InputStreamReader(socket.getInputStream()))
                out.println(cmd)
                reader.readLine() ?: "error: empty response"
            }
        } catch (e: Exception) {
            "error: ${e.message}"
        }
    }
}

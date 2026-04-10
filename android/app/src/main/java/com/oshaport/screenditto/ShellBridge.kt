package com.oshaport.screenditto

import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.ServerSocket
import java.io.PrintWriter

/**
 * ScreenDitto Shell Server
 * This process runs as the 'shell' user, granting background powers.
 */
object ShellBridge {
    @JvmStatic
    fun main(args: Array<String>) {
        try {
            val port = 8003
            val serverSocket = ServerSocket(port)
            println("ScreenDitto Shell Server active on port $port")

            var acceptTraffic = true

            while (true) {
                val client = serverSocket.accept()
                val reader = BufferedReader(InputStreamReader(client.getInputStream()))
                val writer = PrintWriter(client.getOutputStream(), true)

                val command = reader.readLine()
                if (command != null) {
                    val cmdStr = command.trim()
                    
                    if (cmdStr == "set_traffic_off") {
                        acceptTraffic = false
                        writer.println("success")
                        client.close()
                        continue
                    } else if (cmdStr == "set_traffic_on") {
                        acceptTraffic = true
                        writer.println("success")
                        client.close()
                        continue
                    } else if (cmdStr == "status") {
                        writer.println(if (acceptTraffic) "active" else "disabled")
                        client.close()
                        continue
                    } else if (cmdStr == "kill") {
                        writer.println("success")
                        client.close()
                        System.exit(0)
                        continue
                    }

                    if (!acceptTraffic && !cmdStr.startsWith("CHECK_ALIVE")) {
                        writer.println("error: traffic disabled by user")
                        client.close()
                        continue
                    }

                    // Strict command parsing
                    val parts = cmdStr.split(" ")
                    val opcode = parts[0]
                    var shellToExecute: String? = null

                    when (opcode) {
                        "CHECK_ALIVE" -> {
                            writer.println("alive")
                        }
                        "CHECK_SERVER" -> {
                            shellToExecute = "test -f /data/local/tmp/scrcpy-server-v3.1 && echo ok || echo no"
                        }
                        "CLEAN_TMP" -> {
                            shellToExecute = "rm -f /data/local/tmp/scrcpy_srv.b64"
                        }
                        "APPEND_TMP" -> {
                            if (parts.size >= 2) {
                                val b64Chunk = parts[1]
                                shellToExecute = "printf '%s' '$b64Chunk' >> /data/local/tmp/scrcpy_srv.b64"
                            }
                        }
                        "DECODE_SERVER" -> {
                            shellToExecute = "base64 -d /data/local/tmp/scrcpy_srv.b64 > /data/local/tmp/scrcpy-server-v3.1 && chmod +x /data/local/tmp/scrcpy-server-v3.1 && rm /data/local/tmp/scrcpy_srv.b64 && echo ok"
                        }
                        "KILL_STALE" -> {
                            shellToExecute = "pkill -9 -f 'com.genymobile.scrcpy.Server'; pkill -9 -f 'com.oshaport.screenditto.TcpBridge'; true"
                        }
                        "START_PROCESSES" -> {
                            if (parts.size >= 3) {
                                val windowsIp = parts[1]
                                val maxSize = parts[2]
                                val sizeArg = if (maxSize.toInt() > 0) "max_size=$maxSize " else ""
                                val bridgeCmd = "CLASSPATH=/data/local/tmp/screenditto-bridge.apk app_process /system/bin com.oshaport.screenditto.TcpBridge $windowsIp 27183 scrcpy_00000000 </dev/null >/data/local/tmp/tcpbridge.log 2>&1 &"
                                val serverCmd = "CLASSPATH=/data/local/tmp/scrcpy-server-v3.1 app_process / com.genymobile.scrcpy.Server 3.1 tunnel_forward=false video=true audio=true control=true video_codec=h264 audio_codec=raw video_encoder=c2.qti.avc.encoder ${sizeArg}video_bit_rate=8000000 max_fps=60 downsize_on_error=true send_device_meta=false send_frame_meta=true send_dummy_byte=false send_codec_meta=false scid=0 </dev/null >/data/local/tmp/scrcpy.log 2>&1 &"
                                shellToExecute = "$bridgeCmd $serverCmd"
                            }
                        }
                        else -> {
                            writer.println("error: unknown safe command")
                        }
                    }

                    if (shellToExecute != null) {
                        try {
                            val process = Runtime.getRuntime().exec(arrayOf("sh", "-c", "$shellToExecute 2>&1"))
                            val stdout = process.inputStream.bufferedReader().use { it.readText() }.trim()
                            process.waitFor(5, java.util.concurrent.TimeUnit.SECONDS)
                            if (stdout.isNotEmpty() && !stdout.startsWith("error")) {
                                writer.println(stdout)
                            } else if (stdout.startsWith("error")) {
                                writer.println(stdout)
                            } else {
                                writer.println("success")
                            }
                        } catch (e: Exception) {
                            writer.println("error: ${e.message}")
                        }
                    }
                }
                client.close()
            }
        } catch (e: Exception) {
            e.printStackTrace()
        }
    }
}

package com.oshaport.screenditto

import android.net.LocalServerSocket
import java.net.Socket
import java.util.concurrent.Executors

/**
 * TcpBridge — bridges localabstract:scrcpy_00000000 to outbound TCP connections.
 */
object TcpBridge {

    @JvmStatic
    fun main(args: Array<String>) {
        require(args.size >= 2) { "[TcpBridge] Usage: TcpBridge <host> <port> [name]" }

        val host = args[0]
        val port = args[1].toInt()
        val name = if (args.size > 2) args[2] else "scrcpy_00000000"
        val pool = Executors.newCachedThreadPool()

        val server = try {
            LocalServerSocket(name)
        } catch (e: Exception) {
            println("[TcpBridge] Error: Could not listen on localabstract:$name: ${e.message}")
            return
        }

        println("[TcpBridge] Listening on localabstract:$name -> $host:$port")
        System.out.flush()

        Runtime.getRuntime().addShutdownHook(Thread {
            server.runCatching { close() }
            pool.shutdownNow()
        })

        while (true) {
            try {
                val local = server.accept()
                println("[TcpBridge] scrcpy-server connected, dialing $host:$port")
                System.out.flush()

                // Dial sequentially for the first few connections to ensure order
                val tcp = Socket(host, port)

                pool.submit {
                    try {
                        fun pipe(src: java.io.InputStream, dst: java.io.OutputStream) =
                            Thread {
                                try {
                                    val buf = ByteArray(65536)
                                    var n: Int
                                    while (src.read(buf).also { n = it } != -1) dst.write(buf, 0, n)
                                } catch (_: Exception) {}
                                runCatching { src.close() }
                                runCatching { dst.close() }
                            }.also { it.isDaemon = true; it.start() }

                        pipe(local.inputStream, tcp.outputStream)
                        pipe(tcp.inputStream, local.outputStream)
                    } catch (e: Exception) {
                        println("[TcpBridge] Error bridging: ${e.message}")
                        local.runCatching { close() }
                    }
                }
            } catch (e: Exception) {
                if (!server.fileDescriptor.valid()) break
                e.printStackTrace()
            }
        }
    }
}

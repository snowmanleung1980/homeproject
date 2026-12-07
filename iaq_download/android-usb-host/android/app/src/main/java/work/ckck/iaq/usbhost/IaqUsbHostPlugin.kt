package work.ckck.iaq.usbhost

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbDeviceConnection
import android.hardware.usb.UsbEndpoint
import android.hardware.usb.UsbInterface
import android.hardware.usb.UsbManager
import android.os.Build
import android.util.Base64
import com.getcapacitor.JSArray
import com.getcapacitor.JSObject
import com.getcapacitor.Plugin
import com.getcapacitor.PluginCall
import com.getcapacitor.PluginMethod
import com.getcapacitor.annotation.CapacitorPlugin
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import java.util.UUID
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Transport-only USB Host plugin (plan §0 R1).
 * - All bulkTransfer on Dispatchers.IO
 * - bulkIn timeout loop: ZLP/0-length continues until total timeout
 * - openDevice dynamically scans iface + pairs OUT/IN bulk EPs
 * - FTDI controlTransfer bmRequestType 0x40; return >= 0 required
 * - No FTDI status stripping here (JS Am520FtdiDriver only)
 */
@CapacitorPlugin(name = "IaqUsbHost")
class IaqUsbHostPlugin : Plugin() {

    companion object {
        private const val ACTION_USB_PERMISSION = "work.ckck.iaq.usbhost.USB_PERMISSION"
        private const val FTDI_VID = 0x0403
        private const val FTDI_PID = 0x6001
        private const val TSI_VID = 0x0894
        private const val TSI_PID = 0x0008
        private const val USB_CLASS_VENDOR_SPEC = 0xFF
    }

    private data class OpenHandle(
        val id: String,
        val device: UsbDevice,
        val connection: UsbDeviceConnection,
        val iface: UsbInterface,
        val epOut: UsbEndpoint,
        val epIn: UsbEndpoint,
    )

    private var active: OpenHandle? = null

    private fun usbManager(): UsbManager =
        context.getSystemService(Context.USB_SERVICE) as UsbManager

    @PluginMethod
    fun listDevices(call: PluginCall) {
        val mgr = usbManager()
        val arr = JSArray()
        for (device in mgr.deviceList.values) {
            if (!isSupported(device)) continue
            val o = JSObject()
            o.put("vendorId", device.vendorId)
            o.put("productId", device.productId)
            o.put("deviceName", device.deviceName)
            o.put("productName", device.productName ?: "")
            o.put("hasPermission", mgr.hasPermission(device))
            arr.put(o)
        }
        val ret = JSObject()
        ret.put("devices", arr)
        call.resolve(ret)
    }

    @PluginMethod
    fun openDevice(call: PluginCall) {
        val vid = call.getInt("vendorId") ?: run {
            call.reject("vendorId required")
            return
        }
        val pid = call.getInt("productId") ?: run {
            call.reject("productId required")
            return
        }

        try {
            val result = runBlocking {
                withContext(Dispatchers.IO) {
                    openDeviceIo(vid, pid)
                }
            }
            call.resolve(result)
        } catch (e: Exception) {
            call.reject(e.message ?: "openDevice failed", e)
        }
    }

    private fun openDeviceIo(vid: Int, pid: Int): JSObject {
        closeActiveLocked()
        val mgr = usbManager()
        val device = mgr.deviceList.values.firstOrNull {
            it.vendorId == vid && it.productId == pid
        } ?: throw IllegalStateException("USB device $vid:$pid not attached")

        if (!mgr.hasPermission(device)) {
            requestPermissionBlocking(mgr, device)
        }

        val pair = findBulkPair(device)
            ?: throw IllegalStateException("No vendor/FTDI interface with bulk OUT+IN on $vid:$pid")

        val connection = mgr.openDevice(device)
            ?: throw IllegalStateException("UsbManager.openDevice returned null")

        if (!connection.claimInterface(pair.iface, true)) {
            connection.close()
            throw IllegalStateException("claimInterface(${pair.iface.id}) failed")
        }

        val handle = OpenHandle(
            id = UUID.randomUUID().toString(),
            device = device,
            connection = connection,
            iface = pair.iface,
            epOut = pair.epOut,
            epIn = pair.epIn,
        )
        active = handle

        val ret = JSObject()
        ret.put("handleId", handle.id)
        ret.put("vendorId", device.vendorId)
        ret.put("productId", device.productId)
        ret.put("productName", device.productName ?: "")
        ret.put("interfaceNumber", pair.iface.id)
        ret.put("endpointOut", pair.epOut.address)
        ret.put("endpointIn", pair.epIn.address)
        ret.put("maxPacket", pair.epIn.maxPacketSize)
        return ret
    }

    private data class BulkPair(
        val iface: UsbInterface,
        val epOut: UsbEndpoint,
        val epIn: UsbEndpoint,
    )

    /** Scan interfaces for FTDI or vendor-class; pair USB_DIR_OUT + USB_DIR_IN bulk. */
    private fun findBulkPair(device: UsbDevice): BulkPair? {
        for (i in 0 until device.interfaceCount) {
            val iface = device.getInterface(i)
            val isFtdi = device.vendorId == FTDI_VID && device.productId == FTDI_PID
            val isVendor = iface.interfaceClass == USB_CLASS_VENDOR_SPEC ||
                iface.interfaceClass == UsbConstants.USB_CLASS_VENDOR_SPEC
            if (!isFtdi && !isVendor && !(device.vendorId == TSI_VID && device.productId == TSI_PID)) {
                // Still allow if it has a bulk OUT/IN pair (some descriptors omit class).
                if (iface.interfaceClass != 0 && iface.interfaceClass != USB_CLASS_VENDOR_SPEC) {
                    continue
                }
            }

            var epOut: UsbEndpoint? = null
            var epIn: UsbEndpoint? = null
            for (e in 0 until iface.endpointCount) {
                val ep = iface.getEndpoint(e)
                if (ep.type != UsbConstants.USB_ENDPOINT_XFER_BULK) continue
                if (ep.direction == UsbConstants.USB_DIR_OUT) epOut = ep
                if (ep.direction == UsbConstants.USB_DIR_IN) epIn = ep
            }
            if (epOut != null && epIn != null) {
                return BulkPair(iface, epOut, epIn)
            }
        }
        return null
    }

    private fun isSupported(device: UsbDevice): Boolean {
        return (device.vendorId == FTDI_VID && device.productId == FTDI_PID) ||
            (device.vendorId == TSI_VID && device.productId == TSI_PID)
    }

    /**
     * API 35+: FLAG_MUTABLE PendingIntent (or IMMUTABLE + BroadcastReceiver).
     * We use FLAG_MUTABLE so UsbManager can attach the device extra.
     */
    private fun requestPermissionBlocking(mgr: UsbManager, device: UsbDevice) {
        val latch = CountDownLatch(1)
        val granted = AtomicBoolean(false)
        val filter = IntentFilter(ACTION_USB_PERMISSION)
        val receiver = object : BroadcastReceiver() {
            override fun onReceive(ctx: Context?, intent: Intent?) {
                if (intent?.action != ACTION_USB_PERMISSION) return
                granted.set(intent.getBooleanExtra(UsbManager.EXTRA_PERMISSION_GRANTED, false))
                latch.countDown()
            }
        }

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            context.registerReceiver(receiver, filter, Context.RECEIVER_NOT_EXPORTED)
        } else {
            @Suppress("UnspecifiedRegisterReceiverFlag")
            context.registerReceiver(receiver, filter)
        }

        val flags = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            PendingIntent.FLAG_MUTABLE
        } else {
            0
        }
        val pi = PendingIntent.getBroadcast(
            context,
            0,
            Intent(ACTION_USB_PERMISSION),
            flags,
        )
        mgr.requestPermission(device, pi)

        val ok = latch.await(60, TimeUnit.SECONDS)
        try {
            context.unregisterReceiver(receiver)
        } catch (_: Exception) {
        }
        if (!ok) throw IllegalStateException("USB permission request timed out")
        if (!granted.get()) throw IllegalStateException("USB permission denied")
    }

    @PluginMethod
    fun controlTransfer(call: PluginCall) {
        val requestType = call.getInt("requestType") ?: run {
            call.reject("requestType required")
            return
        }
        val request = call.getInt("request") ?: run {
            call.reject("request required")
            return
        }
        val value = call.getInt("value") ?: 0
        val index = call.getInt("index") ?: 0
        val timeoutMs = call.getInt("timeoutMs") ?: 2000
        val dataB64 = call.getString("dataBase64")
        val data = if (dataB64.isNullOrEmpty()) ByteArray(0) else Base64.decode(dataB64, Base64.DEFAULT)

        try {
            val transferred = runBlocking {
                withContext(Dispatchers.IO) {
                    val handle = requireHandle(call.getString("handleId"))
                    val n = handle.connection.controlTransfer(
                        requestType,
                        request,
                        value,
                        index,
                        data,
                        data.size,
                        timeoutMs,
                    )
                    // R1.4: FTDI 0x40 must return >= 0
                    if (requestType == 0x40 && n < 0) {
                        throw IllegalStateException(
                            "FTDI controlTransfer failed: request=$request value=$value ret=$n",
                        )
                    }
                    if (n < 0) {
                        throw IllegalStateException("controlTransfer failed: ret=$n")
                    }
                    n
                }
            }
            val ret = JSObject()
            ret.put("bytesTransferred", transferred)
            call.resolve(ret)
        } catch (e: Exception) {
            call.reject(e.message ?: "controlTransfer failed", e)
        }
    }

    @PluginMethod
    fun bulkOut(call: PluginCall) {
        val endpointAddr = call.getInt("endpoint") ?: run {
            call.reject("endpoint required")
            return
        }
        val dataB64 = call.getString("dataBase64") ?: run {
            call.reject("dataBase64 required")
            return
        }
        val timeoutMs = call.getInt("timeoutMs") ?: 5000
        val data = Base64.decode(dataB64, Base64.DEFAULT)

        try {
            val n = runBlocking {
                withContext(Dispatchers.IO) {
                    val handle = requireHandle(call.getString("handleId"))
                    val ep = resolveOutEndpoint(handle, endpointAddr)
                    val transferred = handle.connection.bulkTransfer(ep, data, data.size, timeoutMs)
                    if (transferred < 0) {
                        throw IllegalStateException("bulkOut failed: ret=$transferred")
                    }
                    transferred
                }
            }
            val ret = JSObject()
            ret.put("bytesTransferred", n)
            call.resolve(ret)
        } catch (e: Exception) {
            call.reject(e.message ?: "bulkOut failed", e)
        }
    }

    @PluginMethod
    fun bulkIn(call: PluginCall) {
        val endpointAddr = call.getInt("endpoint") ?: run {
            call.reject("endpoint required")
            return
        }
        val maxLength = call.getInt("maxLength") ?: 64
        val timeoutMs = call.getInt("timeoutMs") ?: 8000

        try {
            val payload = runBlocking {
                withContext(Dispatchers.IO) {
                    bulkInIo(call.getString("handleId"), endpointAddr, maxLength, timeoutMs)
                }
            }
            val ret = JSObject()
            ret.put("dataBase64", Base64.encodeToString(payload, Base64.NO_WRAP))
            ret.put("bytesRead", payload.size)
            call.resolve(ret)
        } catch (e: Exception) {
            call.reject(e.message ?: "bulkIn failed", e)
        }
    }

    /**
     * R1.2: ZLP / 0-length is NOT disconnect — keep looping until total timeout,
     * then throw. Positive length returns immediately.
     */
    private fun bulkInIo(
        handleId: String?,
        endpointAddr: Int,
        maxLength: Int,
        timeoutMs: Int,
    ): ByteArray {
        val handle = requireHandle(handleId)
        val ep = resolveInEndpoint(handle, endpointAddr)
        val buf = ByteArray(maxLength.coerceAtLeast(64))
        val deadline = System.nanoTime() + timeoutMs.toLong() * 1_000_000L

        while (true) {
            val remainingMs = ((deadline - System.nanoTime()) / 1_000_000L).toInt()
            if (remainingMs <= 0) {
                throw IllegalStateException("bulkIn timeout (no positive-length data in ${timeoutMs}ms)")
            }
            val slice = remainingMs.coerceAtMost(250).coerceAtLeast(1)
            val n = handle.connection.bulkTransfer(ep, buf, buf.size, slice)
            when {
                n > 0 -> return buf.copyOf(n)
                n == 0 -> {
                    // ZLP / 0-length: continue until total timeout (R1.2)
                    continue
                }
                else -> {
                    // Negative often means timeout on this slice — keep waiting if budget left
                    if (System.nanoTime() >= deadline) {
                        throw IllegalStateException("bulkIn timeout (ret=$n after ${timeoutMs}ms)")
                    }
                    continue
                }
            }
        }
    }

    @PluginMethod
    fun clearHalt(call: PluginCall) {
        // UsbDeviceConnection has no public clearHalt on all APIs; no-op success for hygiene hook.
        call.resolve()
    }

    @PluginMethod
    fun close(call: PluginCall) {
        try {
            runBlocking {
                withContext(Dispatchers.IO) {
                    closeActiveLocked()
                }
            }
            call.resolve()
        } catch (e: Exception) {
            call.reject(e.message ?: "close failed", e)
        }
    }

    private fun requireHandle(handleId: String?): OpenHandle {
        val h = active ?: throw IllegalStateException("No open USB device")
        if (handleId != null && handleId != h.id) {
            throw IllegalStateException("handleId mismatch")
        }
        return h
    }

    private fun resolveOutEndpoint(handle: OpenHandle, address: Int): UsbEndpoint {
        if (handle.epOut.address == address) return handle.epOut
        // Allow passing endpoint number without direction bit
        if ((handle.epOut.address and 0x7F) == (address and 0x7F)) return handle.epOut
        throw IllegalStateException("OUT endpoint 0x${address.toString(16)} not claimed")
    }

    private fun resolveInEndpoint(handle: OpenHandle, address: Int): UsbEndpoint {
        if (handle.epIn.address == address) return handle.epIn
        if ((handle.epIn.address and 0x7F) == (address and 0x7F)) return handle.epIn
        throw IllegalStateException("IN endpoint 0x${address.toString(16)} not claimed")
    }

    private fun closeActiveLocked() {
        val h = active ?: return
        try {
            h.connection.releaseInterface(h.iface)
        } catch (_: Exception) {
        }
        try {
            h.connection.close()
        } catch (_: Exception) {
        }
        active = null
    }

    override fun handleOnDestroy() {
        closeActiveLocked()
        super.handleOnDestroy()
    }
}

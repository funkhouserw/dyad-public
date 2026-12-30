import Darwin
import Foundation

public enum MemoryMeter {
    /// Returns current process `phys_footprint` in MiB via Mach `TASK_VM_INFO`.
    public static func physFootprintMB() -> Double {
        var info = task_vm_info_data_t()
        var count = mach_msg_type_number_t(
            MemoryLayout<task_vm_info_data_t>.stride / MemoryLayout<integer_t>.stride
        )
        let kr: kern_return_t = withUnsafeMutablePointer(to: &info) { ptr in
            ptr.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { intPtr in
                task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), intPtr, &count)
            }
        }
        guard kr == KERN_SUCCESS else { return -1.0 }
        return Double(info.phys_footprint) / (1024.0 * 1024.0)
    }
}

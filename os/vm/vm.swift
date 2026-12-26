// Runs a Linux virtual machine with macOS's own Virtualization framework. No other software is needed.
//
//   vm --disk FILE[:ro]... [--efi FILE] [--share TAG=FOLDER[:ro]]... [--memory MB] [--cpus N] [--mac ADDRESS]
//      [--rosetta] [--serial FILE]
//
// The machine's console is standard input and output, or a file with --serial. SIGTERM and SIGINT press the power
// button; the program ends when the machine has shut down. Killing the program is a power cut.

import Foundation
import Virtualization

func fail(_ message: String) -> Never {
  FileHandle.standardError.write((message + "\n").data(using: .utf8)!)
  exit(2)
}

struct Options {
  var disks: [(path: String, readOnly: Bool)] = []
  var shares: [(tag: String, path: String, readOnly: Bool)] = []
  var efi = "", serial = "", mac = ""
  var memory: UInt64 = 2048
  var cpus = 4
  var rosetta = false
}

func readOnly(_ text: String) -> (String, Bool) {
  text.hasSuffix(":ro") ? (String(text.dropLast(3)), true) : (text, false)
}

func parse() -> Options {
  var o = Options(), rest = CommandLine.arguments.dropFirst().makeIterator()
  while let name = rest.next() {
    if name == "--rosetta" { o.rosetta = true; continue }
    guard let value = rest.next() else { fail("\(name) needs a value") }
    switch name {
    case "--disk": o.disks.append(readOnly(value))
    case "--share":
      let parts = value.split(separator: "=", maxSplits: 1).map(String.init)
      guard parts.count == 2 else { fail("--share looks like TAG=FOLDER") }
      let (path, ro) = readOnly(parts[1])
      o.shares.append((parts[0], path, ro))
    case "--efi": o.efi = value
    case "--serial": o.serial = value
    case "--mac": o.mac = value
    case "--memory": o.memory = UInt64(value) ?? 0
    case "--cpus": o.cpus = Int(value) ?? 0
    default: fail("Unknown option \(name)")
    }
  }
  if o.disks.isEmpty { fail("Give at least one --disk") }
  return o
}

func configuration(_ o: Options) throws -> VZVirtualMachineConfiguration {
  let c = VZVirtualMachineConfiguration()
  c.platform = VZGenericPlatformConfiguration()
  c.cpuCount = o.cpus
  c.memorySize = o.memory * 1024 * 1024
  let boot = VZEFIBootLoader(), variables = URL(fileURLWithPath: o.efi.isEmpty ? o.disks[0].path + ".efi" : o.efi)
  boot.variableStore = FileManager.default.fileExists(atPath: variables.path)
    ? VZEFIVariableStore(url: variables) : try VZEFIVariableStore(creatingVariableStoreAt: variables)
  c.bootLoader = boot
  // With the automatic cache mode, a Linux guest under load got damaged pages: its kernel stopped with a corrupted stack.
  c.storageDevices = try o.disks.map { disk in
    VZVirtioBlockDeviceConfiguration(attachment: try VZDiskImageStorageDeviceAttachment(
      url: URL(fileURLWithPath: disk.path), readOnly: disk.readOnly, cachingMode: .cached, synchronizationMode: .fsync))
  }
  let network = VZVirtioNetworkDeviceConfiguration()
  network.attachment = VZNATNetworkDeviceAttachment()
  if !o.mac.isEmpty {
    guard let address = VZMACAddress(string: o.mac) else { fail("\(o.mac) is not a MAC address") }
    network.macAddress = address
  }
  c.networkDevices = [network]
  c.entropyDevices = [VZVirtioEntropyDeviceConfiguration()]
  c.memoryBalloonDevices = [VZVirtioTraditionalMemoryBalloonDeviceConfiguration()]

  let console = VZVirtioConsoleDeviceSerialPortConfiguration()
  if o.serial.isEmpty {
    console.attachment = VZFileHandleSerialPortAttachment(fileHandleForReading: .standardInput, fileHandleForWriting: .standardOutput)
  } else {
    console.attachment = try VZFileSerialPortAttachment(url: URL(fileURLWithPath: o.serial), append: false)
  }
  c.serialPorts = [console]

  var shares: [VZDirectorySharingDeviceConfiguration] = o.shares.map { share in
    let device = VZVirtioFileSystemDeviceConfiguration(tag: share.tag)
    device.share = VZSingleDirectoryShare(directory: VZSharedDirectory(url: URL(fileURLWithPath: share.path), readOnly: share.readOnly))
    return device
  }
  if o.rosetta {
    guard VZLinuxRosettaDirectoryShare.availability == .installed else { fail("Rosetta for Linux is not installed on this Mac") }
    let device = VZVirtioFileSystemDeviceConfiguration(tag: "rosetta")
    device.share = try VZLinuxRosettaDirectoryShare()
    shares.append(device)
  }
  c.directorySharingDevices = shares
  try c.validate()
  return c
}

final class Watcher: NSObject, VZVirtualMachineDelegate {
  func guestDidStop(_ virtualMachine: VZVirtualMachine) { exit(0) }
  func virtualMachine(_ virtualMachine: VZVirtualMachine, didStopWithError error: Error) { fail("The machine stopped: \(error.localizedDescription)") }
}

let options = parse()
let machine: VZVirtualMachine
do { machine = VZVirtualMachine(configuration: try configuration(options)) } catch { fail("This machine cannot be built: \(error.localizedDescription)") }
let watcher = Watcher()
machine.delegate = watcher
var signals: [DispatchSourceSignal] = []
for number in [SIGTERM, SIGINT] {
  signal(number, SIG_IGN)
  let source = DispatchSource.makeSignalSource(signal: number, queue: .main)
  source.setEventHandler { do { try machine.requestStop() } catch { exit(1) } }
  source.resume()
  signals.append(source)
}
machine.start { result in if case .failure(let error) = result { fail("The machine did not start: \(error.localizedDescription)") } }
dispatchMain()

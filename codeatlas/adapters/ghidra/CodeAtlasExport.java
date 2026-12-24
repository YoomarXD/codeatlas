// Exports every function and call of a program to CodeAtlas. In the Ghidra window it then keeps
// running in the background and reports each rename as it happens.
//
// Headless: analyzeHeadless DIR PROJECT -process PROGRAM -noanalysis -readOnly
//           -scriptPath codeatlas/adapters/ghidra -postScript CodeAtlasExport.java "CodeAtlas project"
//
// @category CodeAtlas

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

import ghidra.app.script.GhidraScript;
import ghidra.framework.model.*;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.*;
import ghidra.program.util.*;

public class CodeAtlasExport extends GhidraScript {

	/** Reports renames for as long as the program is open. */
	private static class Follower implements DomainObjectListener {
		private final Program program;
		private final Path file;

		Follower(Program program, Path file) {
			this.program = program;
			this.file = file;
		}

		@Override
		public void domainObjectChanged(DomainObjectChangedEvent event) {
			StringBuilder rows = new StringBuilder();
			Set<Address> seen = new HashSet<>();
			for (DomainObjectChangeRecord record : event) {
				EventType type = record.getEventType();
				boolean naming = type == ProgramEvent.SYMBOL_RENAMED || type == ProgramEvent.SYMBOL_ADDED ||
					type == ProgramEvent.SYMBOL_PRIMARY_STATE_CHANGED || type == ProgramEvent.SYMBOL_SCOPE_CHANGED;
				if (naming && record instanceof ProgramChangeRecord change && change.getStart() != null) {
					seen.add(change.getStart());
				}
			}
			for (Address address : seen) {
				Function function = program.getFunctionManager().getFunctionAt(address);
				if (function != null) {
					rows.append(address).append('\t').append(name(function)).append('\n');
				}
			}
			if (rows.length() > 0) {
				try {
					Files.writeString(file, rows, StandardCharsets.UTF_8, StandardOpenOption.CREATE,
						StandardOpenOption.APPEND);
				}
				catch (IOException e) {
					ghidra.util.Msg.error(this, "CodeAtlas could not record a rename", e);
				}
			}
		}
	}

	private static final Map<Program, Follower> FOLLOWERS = new WeakHashMap<>();

	private static String name(Function function) {
		return function.getName(true);
	}

	private static String quote(String text) {
		StringBuilder out = new StringBuilder("\"");
		for (char c : text.toCharArray()) {
			if (c == '"' || c == '\\') {
				out.append('\\').append(c);
			}
			else if (c < 0x20 || Character.isSurrogate(c)) {
				out.append(String.format("\\u%04x", (int) c));
			}
			else {
				out.append(c);
			}
		}
		return out.append('"').toString();
	}

	private Path home() {
		String chosen = System.getenv("CODEATLAS_HOME");
		return chosen != null ? Path.of(chosen)
				: Path.of(System.getProperty("user.home"), ".local/state/codeatlas");
	}

	@Override
	public void run() throws Exception {
		String[] args = getScriptArgs();
		String project = args.length > 0 ? args[0] : askString("CodeAtlas", "Show this binary in which project?");
		boolean follow = !isRunningHeadless() || (args.length > 1 && args[1].equals("follow"));
		String program = currentProgram.getDomainFile().getName();
		Path folder = Files.createDirectories(home().resolve("ghidra"));
		String file = program.replaceAll("[^\\w.-]", "_");
		Path target = folder.resolve(file + ".json");
		Path draft = folder.resolve(file + ".part");

		int count = 0;
		int calls = 0;
		try (PrintWriter out = new PrintWriter(Files.newBufferedWriter(draft, StandardCharsets.UTF_8))) {
			out.print("{\"project\":" + quote(project) + ",\"program\":" + quote(program) + ",\"language\":" +
				quote(currentProgram.getLanguageID().toString()) + ",\"path\":" +
				quote(String.valueOf(currentProgram.getExecutablePath())) + ",\n\"functions\":[");
			// [address, name, size, is a thunk]
			for (Function f : currentProgram.getFunctionManager().getFunctions(true)) {
				monitor.checkCancelled();
				out.print((count++ == 0 ? "\n" : ",\n") + "[" + quote(f.getEntryPoint().toString()) + "," +
					quote(name(f)) + "," + f.getBody().getNumAddresses() + "," + (f.isThunk() ? 1 : 0) + "]");
			}
			out.print("],\n\"calls\":[");
			for (Function f : currentProgram.getFunctionManager().getFunctions(true)) {
				monitor.checkCancelled();
				for (Function to : f.getCalledFunctions(monitor)) {
					if (!to.isExternal()) {
						out.print((calls++ == 0 ? "\n" : ",\n") + "[" + quote(f.getEntryPoint().toString()) + "," +
							quote(to.getEntryPoint().toString()) + "]");
					}
				}
			}
			out.print("]}\n");
		}
		// The export has the current names, so earlier renames are already in it.
		Files.deleteIfExists(folder.resolve(file + ".renames"));
		Files.move(draft, target, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
		println("CodeAtlas: " + count + " functions and " + calls + " calls in " + target);

		if (follow) {
			Follower old = FOLLOWERS.remove(currentProgram);
			if (old != null) {
				currentProgram.removeListener(old);
			}
			Follower follower = new Follower(currentProgram, folder.resolve(file + ".renames"));
			currentProgram.addListener(follower);
			FOLLOWERS.put(currentProgram, follower);
			println("CodeAtlas: renames now show up on the map as they happen");
		}
	}
}

# Proposed common IHP padless-core reference conditions, issue #593.
# This is NOT board/package/IO-cell signoff. See ../README.md and the generated binding receipt.
# Read only after Liberty/netlist link. Source a qualified exact-pin binding
# manifest first: it must set ::n2a_pin_bindings, keyed as documented.
set_units -time ns -capacitance pF
namespace eval n2a_ref { variable roles {}; variable io_records {}; variable used_bindings {} }
proc n2a_bus {base width} {
    set result {}
    for {set i 0} {$i < $width} {incr i} { lappend result [format {%s[%d]} $base $i] }
    return $result
}
proc n2a_exact_ports {names} {
    set result {}
    foreach name $names {
        set objects [get_ports -quiet [list $name]]
        if {[llength $objects] != 1 || [get_full_name [lindex $objects 0]] ne $name} {
            error "Missing/ambiguous exact reference port: $name"
        }
        lappend result [lindex $objects 0]
    }
    return $result
}
proc n2a_ports {names role} {
    foreach name $names {
        if {[dict exists $::n2a_ref::roles $name]} { error "Port classified twice: $name" }
        dict set ::n2a_ref::roles $name $role
    }
    return [n2a_exact_ports $names]
}
proc n2a_pins {key {count -1}} {
    if {![info exists ::n2a_pin_bindings] || ![dict exists $::n2a_pin_bindings $key]} {
        error "Missing qualified mapped-pin binding: $key"
    }
    set names [dict get $::n2a_pin_bindings $key]
    if {[llength $names] == 0 || ($count >= 0 && [llength $names] != $count)} {
        error "Empty/wrong-size binding $key: [llength $names], expected $count"
    }
    if {[llength $names] != [llength [lsort -unique $names]]} { error "Duplicate pin in $key" }
    set result {}
    foreach name $names {
        set objects [get_pins -quiet [list $name]]
        if {[llength $objects] != 1 || [get_full_name [lindex $objects 0]] ne $name} {
            error "Missing/ambiguous exact mapped pin: $key => $name"
        }
        lappend result [lindex $objects 0]
    }
    dict set ::n2a_ref::used_bindings $key $names
    return $result
}
proc n2a_launch {key {count -1}} {
    # OpenSTA -from accepts register CELLS/clock pins, not flop Q pins.
    # Keep the binding at Q for traceable logical-bit provenance, then resolve
    # its exact single-bit sequential-cell parent for register-start semantics.
    set pins [n2a_pins $key $count]
    set cells [get_cells -of_objects $pins]
    if {[llength $cells] == 0} {error "No launch cells for $key"}
    return $cells
}
proc n2a_in {names clk minimum maximum {fall 0}} {
    set ports [n2a_ports $names input_data]
    set edge {}
    if {$fall} { set edge {-clock_fall} }
    set_input_delay -clock $clk {*}$edge -min $minimum $ports
    set_input_delay -clock $clk {*}$edge -max $maximum $ports
    foreach name $names {dict set ::n2a_ref::io_records $name [list input $clk $minimum $maximum $fall]}
    return $ports
}
proc n2a_out {names clk minimum maximum} {
    set ports [n2a_ports $names output_data]
    set_output_delay -clock $clk -min $minimum $ports
    set_output_delay -clock $clk -max $maximum $ports
    foreach name $names {dict set ::n2a_ref::io_records $name [list output $clk $minimum $maximum]}
    return $ports
}
proc n2a_common_electrical {} {
    # Clock inputs use transition + zero early/late source latency, not data
    # input delays. Network latency is ideal before CTS and propagated after.
    set_input_transition -min 0.100 [all_inputs]
    set_input_transition -max 0.100 [all_inputs]
    set_clock_transition -min 0.100 [all_clocks]
    set_clock_transition -max 0.100 [all_clocks]
    set_clock_uncertainty -setup 0.200 [all_clocks]
    set_clock_uncertainty -hold 0.100 [all_clocks]
    set_clock_latency -source -early 0.000 [get_clocks $::n2a_ref::root_clocks]
    set_clock_latency -source -late 0.000 [get_clocks $::n2a_ref::root_clocks]
    # Every output bit, including constants/OE/clock forwards, sees 50 fF.
    set_load -min 0.050 [all_outputs]
    set_load -max 0.050 [all_outputs]
}
proc n2a_scalar_cdc {source first second {width 1}} {
    set first_pins [n2a_pins $first $width]
    n2a_pins $second $width
    # Only asynchronous arrival at this explicitly identified first D pin;
    # first Q -> second D remains a normal setup/hold path.
    set_false_path -from $source -to $first_pins
}
proc n2a_jtag_exceptions {} {
    set command_q [n2a_launch jtag_command_q]
    set command_d [n2a_pins jtag_command_d]
    set response_q [n2a_launch jtag_response_q]
    set response_d [n2a_pins jtag_response_d]
    # Held bundled-data mailboxes, common/jtag/HAS + both board SDCs.
    # Delays remain timed; no asynchronous CPU/TCK clock group.
    set_max_delay 80.000 -from $command_q -to $command_d
    set_min_delay 0.000 -from $command_q -to $command_d
    set_max_delay 100.000 -from $response_q -to $response_d
    set_min_delay 0.000 -from $response_q -to $response_d
    n2a_scalar_cdc [n2a_launch jtag_request_q 1] jtag_req_first_d jtag_req_second_d
    n2a_scalar_cdc [n2a_launch jtag_ack_q 1] jtag_ack_first_d jtag_ack_second_d
    # Preserve the existing named first-stage reset exceptions. Do NOT cut
    # the second-stage async controls or downstream recovery/removal checks.
    foreach side {sys scan} {
        set_false_path -to [n2a_pins jtag_${side}_reset_first_async 1]
        n2a_pins jtag_${side}_reset_second_async 1
        n2a_pins jtag_${side}_reset_second_d 1
    }
}
proc n2a_port_coverage {expected_inputs expected_outputs expected_clocks} {
    set inputs [all_inputs]; set outputs [all_outputs]
    if {[llength $inputs] != $expected_inputs || [llength $outputs] != $expected_outputs} {
        error "Reference port-count drift: inputs [llength $inputs]/$expected_inputs outputs [llength $outputs]/$expected_outputs"
    }
    foreach kind {input output} {
        if {$kind eq "input"} { set objects $inputs } else { set objects $outputs }
        foreach obj $objects {
            set name [get_full_name $obj]
            if {![dict exists $::n2a_ref::roles $name]} { error "Unclassified port: $name" }
            if {![string match ${kind}_* [dict get $::n2a_ref::roles $name]]} {
                error "Wrong port direction: $name"
            }
        }
    }
    set actual {}
    foreach clock [all_clocks] { lappend actual [get_full_name $clock] }
    if {[lsort $actual] ne [lsort $expected_clocks]} { error "Reference clock inventory drift: $actual" }
    puts "N2A_REFERENCE_PORT_COVERAGE inputs=$expected_inputs outputs=$expected_outputs clocks=[llength $actual]"
}

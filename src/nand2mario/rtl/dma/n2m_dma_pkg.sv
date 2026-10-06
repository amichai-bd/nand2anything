`default_nettype none

// OAM DMA facts owned by the nand2mario DMA subsystem: the DMA register
// address, the transfer length, the source page aliasing and the CPU
// destinations that stay reachable during a transfer.
package n2m_dma_pkg;
  localparam logic [15:0] DMA_ADDRESS    = 16'hFF46;
  localparam int unsigned TRANSFER_BYTES = 160;  // one byte per machine cycle

  // The written value is the source page: $XX00-$XX9F. Pages $E0-$FF read
  // the WRAM echo, that is page $XX - $20 (DMG behavior for the external
  // bus; OAM, the I/O window and HRAM are never a source).
  function automatic logic [7:0] source_page(input logic [7:0] page);
    return (page >= 8'hE0) ? (page - 8'h20) : page;
  endfunction

  // While a transfer runs the CPU reaches only HRAM ($FF80-$FFFE, the DMG
  // rule). Every other address, including the I/O window (so the DMA
  // register itself) and IE, reads open bus and drops its write.
  localparam logic [15:0] HRAM_FIRST = 16'hFF80;
  localparam logic [15:0] HRAM_LAST  = 16'hFFFE;

  function automatic logic restricted(input logic [15:0] address);
    return (address < HRAM_FIRST) || (address > HRAM_LAST);
  endfunction
endpackage

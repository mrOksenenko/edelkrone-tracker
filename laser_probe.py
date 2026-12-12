"""Read-only: does this head report a laser module? Reads the raw status frame. Sends no command, moves nothing."""
import edelkrone

device = edelkrone.connect(mac="4C:11:AE:7A:68:94")
try:
    device.refresh()
    session = device.point._session          # internal handle, read only
    st = session.state.general_status
    print("have_laser_module        ", st.have_laser_module)
    print("head state               ", st.state)
    print("ui_state                 ", st.ui_state)
    print("current_focus_distance_cm", st.current_focus_distance_cm)
    print("laser offsets x/z (mm*100)", st.laser_x_offset_mm100x, st.laser_z_offset_mm100x, " (index", st.laser_x_offset_ind, st.laser_z_offset_ind, ")")
    print("target_valid             ", list(st.target_valid))
finally:
    device.move.stop()
    device.disconnect()

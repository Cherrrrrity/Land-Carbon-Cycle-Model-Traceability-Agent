! Three-pool benchmark with a one-day Euler step.
module three_pool_model
  implicit none
contains
  subroutine carbon_step(veg, litter, soil)
    real, intent(inout) :: veg, litter, soil
    real, parameter :: dt = 1.0, c_input = 2.0
    real, parameter :: k_veg = 0.10, k_litter_to_soil = 0.20
    real, parameter :: k_litter_resp = 0.10, k_soil_resp = 0.05
    real :: incoming, veg_to_litter, litter_to_soil, litter_resp, soil_resp

    incoming = c_input
    veg_to_litter = k_veg * veg
    litter_to_soil = k_litter_to_soil * litter
    litter_resp = k_litter_resp * litter
    soil_resp = k_soil_resp * soil

    veg = veg + dt * (incoming - veg_to_litter)
    litter = litter + dt * &
      (veg_to_litter - litter_to_soil - litter_resp)
    soil = soil + dt * (litter_to_soil - soil_resp)
  end subroutine carbon_step

  subroutine advance(veg, litter, soil)
    real, intent(inout) :: veg, litter, soil
    call carbon_step(veg, litter, soil)
  end subroutine advance
end module three_pool_model

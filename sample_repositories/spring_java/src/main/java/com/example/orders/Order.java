package com.example.orders;

import jakarta.persistence.*;

@Entity
@Table(name = "orders")
public class Order {
    @Id
    private Long id;

    @Column(nullable = false)
    private String sku;

    @ManyToOne
    private Customer customer;
}
